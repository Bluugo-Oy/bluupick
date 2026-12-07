# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Mobiilinäyttöjen kenttätyypit ja niistä muodostuva EPCIS 2.0 -tapahtuma.

Jokainen kenttätyyppi kirjoittaa yhteen EPCIS-tapahtuman osaan (target). Käyttäjä ei näe
EPCIS-termejä: hän skannaa lavan, valitsee tuotteen ja syöttää määrän. Rakentaja näyttää
kunkin kentän EPCIS-kohteen, jotta näytön tekijä tietää mitä standarditietoa syntyy.
"""
from __future__ import annotations

import math
from collections import defaultdict
import re
import time
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core import gs1
from core.i18n import loc
from core.models import Location, Party, TradeItem
from epcis.models import Event, EventKey

FIELD_TYPES = {
    "info": {"label": _("Heading / instruction"), "icon": "fa-circle-info", "target": "-",
             "props": ["text"]},
    "scan_sscc": {"label": _("Scan pallet (SSCC)"), "icon": "fa-barcode", "target": "epcList",
                  "props": ["multiple", "source", "target"]},
    "new_sscc": {"label": _("New pallet label (SSCC)"), "icon": "fa-tag", "target": "parentID", "props": []},
    "product_qty": {"label": _("Product, lot and quantity"), "icon": "fa-basket-shopping", "target": "quantityList",
                    "props": ["level", "lot_mode", "target"]},
    "input_lots": {"label": _("Input lots from stock"), "icon": "fa-arrow-right-to-bracket", "target": "inputQuantityList",
                   "props": []},
    "harvest": {"label": _("Harvest details"), "icon": "fa-seedling", "target": "ilmd", "props": []},
    "pack_into": {"label": _("Packed into product"), "icon": "fa-box", "target": "outputQuantityList", "props": []},
    "lot_data": {"label": _("Lot data field (ILMD)"), "icon": "fa-list-check", "target": "ilmd", "props": ["key", "input"]},
    "best_before": {"label": _("Best before date"), "icon": "fa-calendar-check", "target": "ilmd", "props": ["days"]},
    "temperature": {"label": _("Temperature"), "icon": "fa-temperature-half", "target": "sensorElementList", "props": []},
    "quality": {"label": _("Quality check"), "icon": "fa-star-half-stroke", "target": "bg:quality", "props": []},
    "crates": {"label": _("Number of crates"), "icon": "fa-boxes-stacked", "target": "bg:crateCount", "props": []},
    "destination": {"label": _("Receiver"), "icon": "fa-truck-arrow-right", "target": "destinationList",
                    "props": ["stage"]},
    "biz_tx": {"label": _("Business document"), "icon": "fa-file-lines", "target": "bizTransactionList",
               "props": ["tx_type"]},
    "gps": {"label": _("GPS location"), "icon": "fa-location-crosshairs", "target": "bg:geo", "props": []},
    "note": {"label": _("Note"), "icon": "fa-comment", "target": "bg:note", "props": []},
}

DEFAULT_LABELS = {
    "scan_sscc": {"fi": "Skannaa lava", "en": "Scan pallet", "sv": "Skanna pall", "de": "Palette scannen"},
    "new_sscc": {"fi": "Uusi lavatunniste", "en": "New pallet label", "sv": "Ny pallettikett", "de": "Neues Palettenetikett"},
    "product_qty": {"fi": "Tuote ja määrä", "en": "Product and quantity", "sv": "Produkt och mängd", "de": "Produkt und Menge"},
    "input_lots": {"fi": "Raaka-aine-erät", "en": "Input lots", "sv": "Råvarupartier", "de": "Eingangschargen"},
    "harvest": {"fi": "Sadonkorjuu", "en": "Harvest", "sv": "Skörd", "de": "Ernte"},
    "pack_into": {"fi": "Pakataan tuotteeksi", "en": "Packed into", "sv": "Packas som", "de": "Verpackt als"},
    "lot_data": {"fi": "Erätieto", "en": "Lot data", "sv": "Partidata", "de": "Chargendaten"},
    "best_before": {"fi": "Parasta ennen", "en": "Best before", "sv": "Bäst före", "de": "Mindestens haltbar bis"},
    "temperature": {"fi": "Lämpötila", "en": "Temperature", "sv": "Temperatur", "de": "Temperatur"},
    "quality": {"fi": "Laatu", "en": "Quality", "sv": "Kvalitet", "de": "Qualität"},
    "crates": {"fi": "Laatikoita", "en": "Crates", "sv": "Lådor", "de": "Kisten"},
    "destination": {"fi": "Vastaanottaja", "en": "Receiver", "sv": "Mottagare", "de": "Empfänger"},
    "biz_tx": {"fi": "Lähetysluettelo", "en": "Despatch advice", "sv": "Följesedel", "de": "Lieferschein"},
    "gps": {"fi": "Sijainti", "en": "Location", "sv": "Position", "de": "Standort"},
    "note": {"fi": "Huomio", "en": "Note", "sv": "Anteckning", "de": "Notiz"},
    "info": {"fi": "Ohje", "en": "Instruction", "sv": "Instruktion", "de": "Anleitung"},
}


def palette():
    return [{"type": k, "label": str(v["label"]), "icon": v["icon"], "target": v["target"],
             "default_label": DEFAULT_LABELS.get(k, {})} for k, v in FIELD_TYPES.items()]


# ------------------------------------------------------------------ valintalistat käyttäjälle
def _main_location(party: Party, kinds=None):
    qs = party.locations.filter(active=True)
    if kinds:
        q = qs.filter(kind__in=kinds).first()
        if q:
            return q
    return qs.exclude(kind__in=["field", "forest", "vehicle"]).first() or qs.first()


def _own_location(user, party):
    """Käyttäjän nykyinen sijainti, jos se kuuluu kirjaavalle toimijalle ja on aktiivinen."""
    lo = getattr(getattr(user, "profile", None), "location", None)
    return lo if lo and party and lo.party_id == party.id and lo.active else None


def incoming_ssccs(party: Party, loc: Location | None = None):
    """Minulle (ja omaan sijaintiini) lähetetyt, vielä vastaanottamattomat lavat."""
    shipped = EventKey.objects.filter(event__biz_step="shipping", event__dest_gln=party.gln, kind="sscc")\
        .select_related("event").order_by("-event__event_time")[:200]
    if loc and loc.kind in ("store", "dc", "packing"):
        shipped = [k for k in shipped if any(gs1.gln_of(d.get("destination", "")) == loc.gln for d in k.event.doc.get("destinationList", []))
                   or not any(d.get("type") == "location" for d in k.event.doc.get("destinationList", []))]
    out, seen = [], set()
    for k in shipped:
        if k.key in seen:
            continue
        seen.add(k.key)
        if EventKey.objects.filter(key=k.key, event__biz_step="receiving", event__party=party).exists() or _recalled_pallet(k.key):
            continue
        out.append({"value": k.key, "label": gs1.hri(k.key), "sub": k.event.party.name if k.event.party else "",
                    "time": k.event.event_time.isoformat()})
    return out[:40]


def transit_ssccs(party: Party):
    """Lähetetyt mutta vielä vastaanottamattomat yksiköt (kuljettajan näkymä)."""
    out, seen = [], set()
    for k in EventKey.objects.filter(event__biz_step="shipping", kind="sscc").filter(Q(event__party=party) | Q(event__dest_gln=party.gln))\
            .select_related("event", "event__party")\
            .order_by("-event__event_time")[:300]:
        if k.key in seen:
            continue
        seen.add(k.key)
        # vastaanotettu = lähetyksen vastaanottaja on kirjannut vastaanoton (kirjausjärjestyksellä ei väliä)
        if EventKey.objects.filter(key=k.key, event__biz_step="receiving").exclude(event__party=k.event.party).exists():
            continue
        dest = Party.objects.filter(gln=k.event.dest_gln).first()
        out.append({"value": k.key, "label": gs1.hri(k.key),
                    "sub": f"{k.event.party.name if k.event.party else ''} → {dest.name if dest else ''}"})
    return out[:40]


def my_pallets(party: Party, shipped=False):
    """Omat kootut lavat (SSCC), joita ei ole vielä lähetetty / purettu."""
    out, seen = [], set()
    for k in EventKey.objects.filter(role="parent", event__party=party, event__action="ADD")\
            .select_related("event").order_by("-event__event_time")[:300]:
        if k.key in seen:
            continue
        seen.add(k.key)
        done = EventKey.objects.filter(key=k.key, event__party=party).filter(
            Q(event__biz_step="shipping") | Q(event__action="DELETE")).exists()
        if (done and not shipped) or _recalled_pallet(k.key):
            continue
        kids = ", ".join(f"{q.qty:g} × {gs1.lot_of(q.key) or ''}" for q in k.event.keys.filter(role="child")[:3])
        out.append({"value": k.key, "label": gs1.hri(k.key), "sub": kids})
    return out[:40]


def received_pallets(party: Party):
    """Vastaanotetut lavat (SSCC), joita toimija ei ole vielä lähettänyt eteenpäin (esim. terminaali lähettää lavan sellaisenaan)."""
    out, seen = [], set()
    for k in EventKey.objects.filter(event__party=party, event__biz_step="receiving", kind="sscc")\
            .select_related("event", "event__party").order_by("-event__event_time")[:300]:
        if k.key in seen:
            continue
        seen.add(k.key)
        if EventKey.objects.filter(key=k.key, event__party=party, event__biz_step="shipping").exists() or _recalled_pallet(k.key):
            continue
        src = Party.objects.filter(gln=k.event.source_gln).first() if k.event.source_gln else None
        out.append({"value": k.key, "label": gs1.hri(k.key), "sub": src.name if src else ""})
    return out[:40]


def stock_lots(party: Party, level=None):
    """Erät, joita toimijalla on jäljellä (oma sadonkorjuu, muunnoksen tuotos tai vastaanotettu, vähennettynä lähetetyllä,
    pakatulla ja myydyllä; epcis.stock). Loppuun kulutettua tai takaisinvedettyä erää ei tarjota."""
    from epcis import stock
    rec = stock.recalled_keys()
    out = []
    for lk, q in stock.balances(party).items():
        if q <= stock.EPS or lk in rec:
            continue
        gtin, _s, lot = lk.partition("|")
        it = TradeItem.objects.filter(gtin=gtin).first()
        if not it or not it.active or (level and it.level != level):
            continue
        out.append({"value": gs1.dl_lgtin(gtin, lot), "label": f"{it.label} · {lot}", "qty": q,
                    "uom": "KGM" if it.level == "bulk" else "", "gtin": it.gtin})
    out.sort(key=lambda x: x["label"])
    return out[:60]


def _recalled_pallet(sscc: str) -> bool:
    from types import SimpleNamespace
    from epcis import stock
    return bool(stock.recalled_in([SimpleNamespace(lot_key="", kind="sscc", key=sscc)]))


def _items_for(user, party):
    """Tuotteet, joita toimija voi kirjata: käyttäjän toimijoiden omat sekä niiden prosessien tuotteet,
    joissa kirjaava toimija on osallisena (esim. pakkaamo kirjaa tuottajan irtomarjaa)."""
    from chain.models import ProcessModel
    from core.access import parties_of
    in_models = {it.pk for m in ProcessModel.objects.filter(status="active").prefetch_related("items")
                 if party.gln in (m.participants or []) for it in m.items.all()}
    return TradeItem.objects.filter(active=True).filter(Q(owner__in=parties_of(user) or [party]) | Q(pk__in=in_models))


def options(user, screen) -> dict:
    from core.access import locations_of
    from . import steps as ST
    from . import steps as _ST
    party = _ST.party_for(screen, user) if hasattr(user, "profile") else None
    if not party:
        return {"error": str(_("Your user is not linked to a party."))}
    if not party.active:
        return {"error": str(_("Your party is inactive. New events cannot be recorded."))}
    opts = {"party": {"name": party.name, "gln": party.gln}}
    model, step = ST.linked(screen)
    shp = ST.shape(screen)
    for f in screen.fields:
        t = f.get("type")
        if t == "scan_sscc":
            src = f.get("source", "incoming")
            opts[f["id"]] = {"incoming": lambda: incoming_ssccs(party, _own_location(user, party)), "transit": lambda: transit_ssccs(party),
                             "received": lambda: received_pallets(party)}.get(src, lambda: my_pallets(party))()
        elif t == "product_qty":
            lvl = f.get("level") or ""
            if model is not None:   # sidottu näyttö: prosessin tuotteet; tuotos ja erän luonti omista tuotteista
                items = model.items.filter(active=True)
                makes = f.get("target") == "outputQuantityList" or shp["biz_step"] == "commissioning"
                if makes and items.filter(owner=party).exists():
                    items = items.filter(owner=party)
            else:
                items = _items_for(user, party)
            if lvl:
                items = items.filter(level=lvl)
            opts[f["id"]] = [{"value": i.gtin, "label": i.label, "uom": "KGM" if i.level == "bulk" else "H87",
                              "level": i.level} for i in items]
            if f.get("lot_mode") == "stock":
                opts[f["id"] + "_lots"] = stock_lots(party, lvl or None)
        elif t == "pack_into":
            items = (model.items.filter(active=True) if model is not None else _items_for(user, party)).filter(level__in=["consumer", "case"])
            opts[f["id"]] = [{"value": i.gtin, "label": i.label, "net_g": i.net_g} for i in items]
        elif t == "input_lots":
            # muunnokseen irtotavaraa; lavalle (lähetys) minkä tahansa pakkaustason eriä, esim. pakkaamon rasiat
            opts[f["id"]] = stock_lots(party, "bulk" if shp["event_type"] == "TransformationEvent" else None)
        elif t == "harvest":
            # käyttäjän sijainnit kirjaavalta toimijalta; ensin pellot ja keruualueet
            mine = list(Location.objects.filter(party=party, active=True)) if user.is_superuser else \
                [lo for lo in locations_of(user) if lo.party_id == party.id and lo.active]
            fields = [lo for lo in mine if lo.kind in ("field", "forest", "farm")] or mine
            opts[f["id"]] = [{"value": lo.id, "label": lo.label, "sub": lo.ext or str(lo.get_kind_display()),
                              "variety": str((lo.attrs or {}).get("variety") or "")} for lo in fields]
        elif t == "destination":
            st = f.get("stage") or ""
            ps = Party.objects.filter(active=True).exclude(id=party.id).exclude(stage__in=["authority", "network", "consumer"])
            nxt = None
            if model is not None:   # sidottu näyttö: seuraavien vaiheiden toimijat (haarassa monta), yksi = valmiiksi valittu
                from epcis.examples import neighbours
                nxts = neighbours(model, step, +1)
                ps = ps.filter(id__in=[p.id for p in nxts]) if nxts else ps.filter(gln__in=model.participants or [])
                nxt = nxts[0] if len(nxts) == 1 else None
            elif st:
                ps = ps.filter(stage=st)
            pos = {p.id: i for i, p in enumerate(nxts)} if model is not None else {}   # haarassa mallin järjestys
            rows = [{"value": p.id, "label": p.name, "sub": p.city, "default": nxt is not None and p.id == nxt.id} for p in ps]
            opts[f["id"]] = sorted(rows, key=lambda r: (not r["default"], pos.get(r["value"], len(pos))))
    return opts


# ------------------------------------------------------------------ tapahtuman muodostus
_LOT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-./_]{0,19}$")   # GS1 AI 10: enintään 20 merkkiä


def _harvest_item(screen, data):
    """Sadonkorjuunäytön tuote (lajike on tuotteen tieto)."""
    for f in screen.fields:
        v = data.get(f.get("id"))
        if f.get("type") == "product_qty" and isinstance(v, dict) and v.get("gtin"):
            return TradeItem.objects.filter(gtin=gs1.gtin14(v["gtin"])).first()
    return None


def new_sscc(party: Party) -> str:
    ref = int(time.time() * 100) % 10 ** (16 - len(party.gcp))
    return gs1.dl_sscc(gs1.sscc(party.gcp, ref, "3"))


def auto_lot(party: Party, prefix: str = "") -> str:
    now = timezone.localtime()
    code = "".join(w[0] for w in party.name.split()[:3]).upper()
    return f"{prefix or code}{now:%y%m%d}-{now:%H%M}"


def _origin_from_inputs(inputs: list[str]) -> dict:
    """Kopioi syöte-erien alkuperätiedot (maa, tilat, sadonkorjuupäivät) uuteen erään."""
    farms, starts, ends, lots = [], [], [], []
    for k in inputs:
        ev = Event.objects.filter(keys__key=k, biz_step="commissioning").first()
        if not ev:
            continue
        il = ev.doc.get("ilmd", {})
        for f in il.get("cbvmda:farmList", []):
            if f not in farms:
                farms.append(f)
        if il.get("cbvmda:harvestStartDate"):
            starts.append(il["cbvmda:harvestStartDate"])
        if il.get("cbvmda:harvestEndDate"):
            ends.append(il["cbvmda:harvestEndDate"])
        lots.append(gs1.lot_of(k))
    out = {"cbvmda:countryOfOrigin": "FI"}
    if farms:
        out["cbvmda:farmList"] = farms
    if starts:
        out["cbvmda:harvestStartDate"] = min(starts)
    if ends:
        out["cbvmda:harvestEndDate"] = max(ends)
    if lots:
        out["bg:originLots"] = lots
    return out


def _num(v):
    """Käyttäjän syöttämä luku (pilkku tai piste); None, jos ei äärellinen luku."""
    try:
        x = float(str(v).strip().replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def build_event(screen, data: dict, user) -> tuple[dict, list[str]]:
    """Muodosta EPCIS 2.0 -tapahtuma mobiilinäytön syötteistä. Palauttaa (tapahtuma, virheet).
    Sidotun näytön tapahtuman pohja tulee prosessin vaiheesta."""
    from . import steps as ST
    shp = ST.shape(screen)
    party = ST.party_for(screen, user)   # vaiheen toimija, jos käyttäjä kuuluu siihen
    errors = []
    if party is None:
        return {}, [str(_("Your user is not linked to a party."))]
    if not party.active:
        return {}, [str(_("Your party is inactive. New events cannot be recorded."))]
    now = timezone.localtime()
    loc_obj = _own_location(user, party) or _main_location(party)
    ev = {
        "type": shp["event_type"],
        "eventTime": now.isoformat(timespec="milliseconds"),
        "eventTimeZoneOffset": now.strftime("%z")[:3] + ":" + now.strftime("%z")[3:],
    }
    if shp["event_type"] != "TransformationEvent":
        ev["action"] = shp["action"] or "OBSERVE"
    ev["bizStep"] = shp["biz_step"]
    if shp["disposition"]:
        ev["disposition"] = shp["disposition"]
    ev["readPoint"] = {"id": loc_obj.uri if loc_obj else party.pgln}
    home = loc_obj if loc_obj and loc_obj.kind in ("store", "dc", "packing", "farm", "buying") and not loc_obj.ext else _main_location(party)
    ev["bizLocation"] = {"id": home.uri if home else party.pgln}
    ilmd = {}
    inputs = []
    lots = []          # raaka-aine-erät (kg)
    new_pallet = ""    # näytöllä luotu lavatunniste
    # sadonkorjuun erä: käyttäjä antaa (pakollinen), tuotteen määrä kirjataan tälle erälle
    harvest_lot = ""
    pack = None        # sadonkorjuun pakkaus kuluttajapakkauksiksi (muunnos sadonkorjuun perään)
    for f in screen.fields:
        if f.get("type") == "harvest":
            hv = data.get(f.get("id"))
            harvest_lot = str(hv.get("lot") or "").strip() if isinstance(hv, dict) else ""
            if not harvest_lot:
                errors.append(str(_("Give the lot.")))
            elif not _LOT.match(harvest_lot):
                errors.append(str(_("The lot may have at most 20 letters, digits and the characters - . / _")))
    for f in screen.fields:
        fid, t = f.get("id"), f.get("type")
        v = data.get(fid)
        label = loc(f.get("label")) or t
        if f.get("required") and v in (None, "", [], {}):
            errors.append(str(_("%(f)s is required.")) % {"f": label})
            continue
        if v in (None, "", [], {}):
            continue
        target = f.get("target") or FIELD_TYPES.get(t, {}).get("target")
        if t == "scan_sscc":
            vals = v if isinstance(v, list) else [v]
            vals = [gs1.normalize(x if str(x).startswith(("http", "urn")) else gs1.dl_sscc(gs1.parse_scan(str(x)).get("00", str(x)))) for x in vals]
            bad = [x for x in vals if gs1.validate_uri(x)]
            if bad:
                errors.append(str(_("Invalid SSCC: %(c)s")) % {"c": gs1.hri(bad[0])})
            if target == "parentID":
                ev["parentID"] = vals[0]
            else:
                ev.setdefault(target, []).extend(vals)
        elif t == "new_sscc":
            new_pallet = new_sscc(party)
            if shp["event_type"] in ("ObjectEvent", "TransactionEvent"):   # lava itse on tapahtuman kohde
                ev.setdefault("epcList", []).append(new_pallet)
            else:
                ev["parentID"] = new_pallet
        elif t == "product_qty":
            if not isinstance(v, dict):
                errors.append(str(_("Choose a product.")))
                continue
            gt = gs1.gtin14(v.get("gtin") or "")
            it = TradeItem.objects.filter(gtin=gt).first()
            if not it:
                errors.append(str(_("Choose a product.")))
                continue
            if not it.active:
                errors.append(str(_("%(p)s is inactive and cannot be recorded.")) % {"p": it.label})
                continue
            lot = v.get("lot") or harvest_lot or auto_lot(party)
            if v.get("lotkey"):
                cls = gs1.normalize(v["lotkey"])
            else:
                cls = gs1.dl_lgtin(gt, lot)
            qty = _num(v.get("qty", ""))
            if qty is None:
                errors.append(str(_("Quantity must be a number.")))
                continue
            if qty <= 0:
                errors.append(str(_("Quantity must be greater than zero.")))
                continue
            q = {"epcClass": cls, "quantity": int(qty) if qty.is_integer() else qty,
                 "uom": "KGM" if it.level == "bulk" else "H87"}
            if q["uom"] == "H87":
                q.pop("uom")
            ev.setdefault(target, []).append(q)
        elif t == "input_lots":
            for row in v if isinstance(v, list) else []:
                qty = _num(row.get("qty")) if isinstance(row, dict) else None
                if qty is None or qty <= 0 or not (row.get("key") or row.get("code")):
                    errors.append(str(_("Quantity must be greater than zero.")))
                    continue
                if row.get("code"):  # lavalapusta skannattu tai käsin syötetty GTIN + erä
                    ai = gs1.parse_scan(str(row["code"]))
                    if not ai.get("01") or not ai.get("10"):
                        errors.append(str(_("The code must contain a GTIN (01) and a lot (10): %(c)s")) % {"c": row["code"]})
                        continue
                    row["key"] = gs1.dl_lgtin(ai["01"], ai["10"])
                k = gs1.normalize(row["key"])
                if gs1.validate_uri(k):
                    errors.append(str(_("The code must contain a GTIN (01) and a lot (10): %(c)s")) % {"c": row.get("code") or row["key"]})
                    continue
                inputs.append(k)
                q = {"epcClass": k, "quantity": int(qty) if qty.is_integer() else qty}
                it = TradeItem.objects.filter(gtin=gs1.gtin14(gs1.gtin_of(k) or "")).first()
                if it is None or it.level == "bulk":   # irtotavara kiloina, pakkaukset kappaleina (ei yksikköä)
                    q["uom"] = "KGM"
                lots.append(q)
        elif t == "pack_into":
            pack = v if isinstance(v, dict) else None
        elif t == "harvest":
            v = v if isinstance(v, dict) else {}
            lo = Location.objects.filter(id=v.get("field"), party=party, active=True).first()
            day = v.get("date") or now.date().isoformat()
            ilmd["cbvmda:harvestStartDate"] = day
            ilmd["cbvmda:harvestEndDate"] = day
            ilmd["cbvmda:countryOfOrigin"] = "FI"
            ilmd["cbvmda:farmList"] = [{"cbvmda:farmID": party.gln, "cbvmda:farmIDType": "GLN"}]
            if lo:
                ev["readPoint"] = {"id": lo.uri}
                ilmd["bg:fieldName"] = lo.label
                if lo.ext or lo.attrs.get("parcel"):   # lohkon tunnus = sijainnin GLN-laajennus
                    ilmd["bg:fieldParcelID"] = lo.ext or lo.attrs["parcel"]
            if (it_h := _harvest_item(screen, data)) is not None and (it_h.attrs or {}).get("variety"):   # lajike tuotteesta
                ilmd["bg:variety"] = str(it_h.attrs["variety"])[:80]
        elif t == "best_before":
            ilmd["cbvmda:bestBeforeDate"] = v
        elif t == "lot_data":
            if f.get("key"):
                if f.get("input") == "number":
                    n = _num(v)
                    if n is None:
                        errors.append(str(_("%(f)s must be a number.")) % {"f": label})
                        continue
                    v = int(n) if n.is_integer() else n
                ilmd[f["key"]] = v if not isinstance(v, str) else v[:200]
        elif t == "temperature":
            tv = _num(v)
            if tv is None:
                errors.append(str(_("Temperature must be a number.")))
                continue
            ev["sensorElementList"] = [{"sensorMetadata": {"time": ev["eventTime"], "deviceID": f"urn:bg:mobile:{user.username}"},
                                        "sensorReport": [{"type": "gs1:Temperature", "value": tv, "uom": "CEL"}]}]
        elif t == "quality":
            v = v if isinstance(v, dict) else {}
            if v.get("brix"):
                brix = _num(v["brix"])
                if brix is None or brix < 0:
                    errors.append(str(_("Sugar content must be a number.")))
                    continue
                ev["bg:brix"] = brix
            if v.get("class"):
                ev["bg:qualityClass"] = v["class"]
        elif t == "crates":
            n = _num(v)
            if n is None or n < 0 or not n.is_integer():
                errors.append(str(_("The number of crates must be a whole number.")))
                continue
            ev["bg:crateCount"] = int(n)
        elif t == "destination":
            p = Party.objects.filter(id=v).first()
            if p:
                dl = _main_location(p)
                ev["sourceList"] = [{"type": "owning_party", "source": party.pgln},
                                    {"type": "location", "source": ev["bizLocation"]["id"]}]
                ev["destinationList"] = [{"type": "owning_party", "destination": p.pgln}] + (
                    [{"type": "location", "destination": dl.uri}] if dl else [])
        elif t == "biz_tx":
            ev.setdefault("bizTransactionList", []).append({"type": f.get("tx_type") or "desadv", "bizTransaction": f"urn:epcglobal:cbv:bt:{party.gln}:{v}"})
        elif t == "gps":
            ev["bg:geo"] = str(v)[:60]
        elif t == "note":
            ev["bg:note"] = str(v)[:500]
    # raaka-aine-erät: muunnoksessa syötteitä, lavalla lavan sisältö, muuten tapahtuman määrät
    if lots:
        if shp["event_type"] == "TransformationEvent":
            ev.setdefault("inputQuantityList", []).extend(lots)
        elif shp["event_type"] == "AggregationEvent":
            ev.setdefault("childQuantityList", []).extend(lots)
        else:
            ev.setdefault("quantityList", []).extend(lots)
            if new_pallet:   # uusi lava: ensin kokoaminen (lava + erät), sitten näytön oma tapahtuma
                ev["_before"] = [{
                    "type": "AggregationEvent", "eventTime": ev["eventTime"], "eventTimeZoneOffset": ev["eventTimeZoneOffset"],
                    "parentID": new_pallet, "childQuantityList": [dict(q) for q in lots], "action": "ADD",
                    "bizStep": "packing", "disposition": "in_progress",
                    "readPoint": dict(ev["readPoint"]), "bizLocation": dict(ev["bizLocation"]),
                    "bg:capturedWith": "Bluupick mobile"}]
    # vastaanotto: lähettäjä, vastaanottaja ja lähetysluettelo lähetystapahtumasta
    if shp["biz_step"] == "receiving" and ev.get("epcList") and "sourceList" not in ev:
        ship = Event.objects.filter(biz_step="shipping", keys__key__in=ev["epcList"]).order_by("-event_time").first()
        if ship:
            for k in ("sourceList", "destinationList", "bizTransactionList"):
                if ship.doc.get(k):
                    ev[k] = ship.doc[k]
    if shp["event_type"] == "TransformationEvent":
        in_berries = {i.berry.casefold() for i in TradeItem.objects.filter(gtin__in=[gs1.gtin14(gs1.gtin_of(k) or "") for k in inputs])}
        out_berries = {i.berry.casefold() for i in TradeItem.objects.filter(
            gtin__in=[gs1.gtin14(gs1.gtin_of(q["epcClass"]) or "") for q in ev.get("outputQuantityList", [])])}
        if in_berries and out_berries and not out_berries <= in_berries:
            errors.append(str(_("The packed product does not match the berry of the input lots.")))
        if inputs:
            ilmd = {**_origin_from_inputs(inputs), **ilmd}
        if "cbvmda:bestBeforeDate" not in ilmd:
            it = None
            for q in ev.get("outputQuantityList", []):
                it = TradeItem.objects.filter(gtin=gs1.gtin14(gs1.gtin_of(q["epcClass"]) or "")).first()
            ilmd["cbvmda:bestBeforeDate"] = (now + timedelta(days=(it.shelf_days if it else 5))).date().isoformat()
        ilmd["bg:packingDate"] = now.date().isoformat()
    if ilmd and shp["event_type"] in ("ObjectEvent", "TransformationEvent"):
        ev["ilmd"] = ilmd
    ev["bg:capturedWith"] = "Bluupick mobile"
    if pack and pack.get("gtin") and not errors:
        after, perr = _pack_after_harvest(ev, pack, now)
        errors += perr
        if after:
            ev["_after"] = [after]
    if not errors:
        errors += _check_stock(ev, party, shp)
    return ev, errors


def _unit(lot_key: str) -> str:
    it = TradeItem.objects.filter(gtin=lot_key.split("|")[0]).first()
    return str(_("kg")) if it is None or it.level == "bulk" else str(_("pcs"))


def _check_stock(ev: dict, party, shp: dict) -> list:
    """Erää ei voi kirjata enempää kuin toimijalla on sitä jäljellä (epcis.stock), eikä takaisinvedettyä erää lainkaan.
    Kulutus: muunnoksen syötteet, lähetyksen määrät sekä myynti ja hävikki. Pakkauksessa tuotos ei voi ylittää syötettä
    pakkauksen nettopainon mukaan (esim. 250 g rasiaan menee 0,25 kg irtomansikkaa)."""
    from epcis import stock
    from epcis.capture import _keys, lot_key_for
    errors = []
    evs = [ev] + list(ev.get("_before", [])) + list(ev.get("_after", []))
    for e in evs:
        for lk in stock.recalled_in(_keys(e)):
            r = stock.recall_of(lk)
            errors.append(str(_("Lot %(l)s has been recalled and cannot be recorded: %(r)s")) % {"l": lk.split("|")[-1], "r": r.reason if r else ""})
    if errors:
        return sorted(set(errors))
    use = defaultdict(float)
    if ev.get("type") == "TransformationEvent":
        rows = ev.get("inputQuantityList", [])
    elif shp["biz_step"] in ("shipping",) + stock.OUT_STEPS:
        rows = ev.get("quantityList", [])
    else:
        rows = []
    for q in rows:
        use[lot_key_for(q.get("epcClass", ""))] += float(q.get("quantity") or 0)
    if use:
        bal = stock.balances(party)
        for lk, q in use.items():
            # tuntematon erä (esim. lavalapusta syötetty, edellinen toimija ei ole vielä kirjannut): ei rajaa, ketju muodostuu
            # myöhemmin tunnisteista. Tunnetusta erästä ei voi kirjata enempää kuin on jäljellä.
            if not lk or lk not in bal:
                continue
            left = max(0.0, bal[lk])
            if q > left + stock.EPS:
                errors.append(str(_("Only %(q)s %(u)s of lot %(l)s is left.")) % {"q": f"{left:g}", "u": _unit(lk), "l": lk.split("|")[-1]})
    # pakkaaminen: tuotospakkausten nettopaino ei voi ylittää syötteenä annettuja kiloja
    if ev.get("type") == "TransformationEvent":
        kg = sum(float(q.get("quantity") or 0) for q in ev.get("inputQuantityList", []) if q.get("uom") == "KGM")
        need = 0.0
        for q in ev.get("outputQuantityList", []):
            it = TradeItem.objects.filter(gtin=gs1.gtin14(gs1.gtin_of(q.get("epcClass", "")) or "")).first()
            if it and it.net_g and not q.get("uom"):
                need += float(q.get("quantity") or 0) * it.net_g / 1000.0
        if kg and need > kg + stock.EPS:
            errors.append(str(_("The packages need %(need)s kg, but the input lots have only %(kg)s kg.")) % {"need": f"{need:g}", "kg": f"{kg:g}"})
    return errors


def _pack_after_harvest(ev: dict, pack: dict, now) -> tuple[dict | None, list]:
    """Sadonkorjuu pakataan heti kuluttajapakkauksiin: TransformationEvent, jossa korjattu irtoerä (kg) on syöte ja
    pakkauserä (kpl) tuotos. Pakkauserällä on sama eränumero ja sadonkorjuun alkuperätiedot, joten passin erä jäljittyy
    pellolle. bizStep commissioning: tapahtuma kuuluu prosessin sadonkorjuuvaiheeseen (sama toimija ja bizStep)."""
    errors = []
    src = [q for q in ev.get("quantityList", []) if gs1.lot_of(q.get("epcClass", ""))]
    it = TradeItem.objects.filter(gtin=gs1.gtin14(pack.get("gtin") or ""), active=True).first()
    if not src or it is None:
        return None, [str(_("Choose a product."))]
    n = _num(pack.get("qty"))
    if n is None or n <= 0 or not float(n).is_integer():
        return None, [str(_("Give the number of packages as a whole number."))]
    kg = sum(float(q.get("quantity") or 0) for q in src if q.get("uom") == "KGM")
    if it.net_g and kg and n * it.net_g > kg * 1000 + 1e-6:
        errors.append(str(_("%(n)s packages of %(g)s g is more than the %(kg)s kg harvested.")) % {"n": int(n), "g": it.net_g, "kg": f"{kg:g}"})
    lot = gs1.lot_of(src[0]["epcClass"])
    inputs = [dict(q) for q in src]
    if it.net_g and kg and len(inputs) == 1 and inputs[0].get("uom") == "KGM":   # pakkauksiin mennyt määrä tuotetiedoista
        used = round(n * it.net_g / 1000.0, 3)
        inputs[0]["quantity"] = int(used) if float(used).is_integer() else used
    il = {k: v for k, v in (ev.get("ilmd") or {}).items() if k.startswith("cbvmda:") or k in ("bg:fieldName", "bg:fieldParcelID", "bg:variety")}
    il.update({"bg:originLots": [gs1.lot_of(q["epcClass"]) for q in src], "bg:packingDate": now.date().isoformat(),
               "cbvmda:bestBeforeDate": (now + timedelta(days=it.shelf_days or 5)).date().isoformat()})
    out = {"type": "TransformationEvent", "eventTime": ev["eventTime"], "eventTimeZoneOffset": ev["eventTimeZoneOffset"],
           "inputQuantityList": inputs,
           "outputQuantityList": [{"epcClass": gs1.dl_lgtin(it.gtin, lot), "quantity": int(n)}],
           "bizStep": "commissioning", "disposition": "active", "readPoint": dict(ev["readPoint"]),
           "bizLocation": dict(ev["bizLocation"]), "ilmd": il, "bg:capturedWith": "Bluupick mobile"}
    return out, errors


def build_events(screen, data: dict, user) -> tuple[list[dict], list[str]]:
    """Näytön kirjaus EPCIS-tapahtumina: tarvittaessa lavan kokoaminen ensin, sitten näytön tapahtuma."""
    ev, errors = build_event(screen, data, user)
    before, after = ev.pop("_before", []), ev.pop("_after", [])
    return before + [ev] + after, errors

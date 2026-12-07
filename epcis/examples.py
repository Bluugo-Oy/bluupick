# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Kirjausesimerkki prosessimallin vaiheelle: EPCIS 2.0 -tapahtuma järjestelmän oikeilla tunnisteilla.

Esimerkki rakennetaan vaiheen määrittelystä (toimija, liiketoimintavaihe, tapahtumatyyppi, vaiheen laji) ja
perustiedoista: vaiheen toimijan GLN ja sijainti, prosessin tuote (GTIN), esimerkkierä ja toimijan
GS1-yritystunnuksesta muodostettu SSCC. Lähetyksessä vastaanottaja on mallin seuraavan vaiheen toimija,
vastaanotossa lähettäjä edellisen vaiheen toimija. Tapahtuma läpäisee kirjauksen tarkistukset sellaisenaan.
"""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from core import gs1
from core.models import Location, Party, TradeItem

# vaiheen lajin oletus-bizStep, jos vaiheelle ei ole valittu liiketoimintavaihetta
KIND_BIZSTEP = {"origin": "commissioning", "transform": "commissioning", "logistics": "shipping",
                "sale": "retail_selling", "other": "inspecting"}
DISPOSITION = {"commissioning": "active", "shipping": "in_transit", "receiving": "in_progress", "retail_selling": "retail_sold",
               "destroying": "destroyed", "inspecting": "conformant", "stocking": "sellable_accessible", "loading": "in_transit",
               "packing": "in_progress", "transforming": "in_progress"}


def step_shape(step) -> dict:
    """Vaiheen tapahtuman pohja: tapahtumatyyppi, action, bizStep ja disposition vaiheen määrittelystä."""
    biz = (step.biz_steps or [None])[0] or KIND_BIZSTEP.get(step.kind, "inspecting")
    etype = (step.event_types or [None])[0] or ("TransformationEvent" if step.kind == "transform" else "ObjectEvent")
    action = "" if etype == "TransformationEvent" else ("ADD" if biz == "commissioning" or etype in ("TransactionEvent", "AggregationEvent") else "OBSERVE")
    return {"event_type": etype, "action": action, "biz_step": biz, "disposition": DISPOSITION.get(biz, "")}


def step_party(model, step) -> Party | None:
    if step.party:
        return Party.objects.filter(gln=step.party).first()
    qs = Party.objects.filter(gln__in=model.participants or [])
    if step.stages:
        qs = qs.filter(stage__in=step.stages)
    return qs.first()


def _location(party: Party, user) -> str:
    """Sijainti: käyttäjän nykyinen sijainti, jos se on vaiheen toimijan, muuten toimijan ensimmäinen aktiivinen sijainti."""
    lo = getattr(getattr(user, "profile", None), "location", None)
    if not (lo and lo.party_id == party.id and lo.active):
        lo = Location.objects.filter(party=party, active=True).order_by("ext", "id").first()
    return lo.uri if lo else gs1.dl_sgln(party.gln)


def neighbours(model, step, direction: int) -> list[Party]:
    """Mallin seuraavien (+1) tai edellisten (-1) vaiheiden toimijat, eri kuin vaiheen oma toimija.
    Haarautuvassa mallissa niitä voi olla monta (esim. tukusta terminaaliin tai suoraan kauppaan)."""
    from chain import engine
    steps = list(model.steps.all())
    me = step_party(model, step)
    # vanhan mallin vaihe ilman toimijaa: toimija päätellään kuten step_party
    defs = [{"key": s.key, "next": s.next, "party": (s.party or (p.gln if (p := step_party(model, s)) else ""))} for s in steps]
    for x in defs:
        if x["key"] == step.key and me:
            x["party"] = me.gln
    glns = (engine.next_parties if direction > 0 else engine.prev_parties)(defs, step.key)
    by = {p.gln: p for p in Party.objects.filter(gln__in=glns)}
    return [by[g] for g in glns if g in by]


def neighbour(model, step, direction: int) -> Party | None:
    """Ensimmäinen seuraava (+1) tai edellinen (-1) toimija (ks. neighbours)."""
    ps = neighbours(model, step, direction)
    return ps[0] if ps else None


def _sscc(party: Party, n: int = 1) -> str:
    gcp = party.gcp if party.gcp and party.gcp.isdigit() else party.gln[:7]
    return gs1.dl_sscc(gs1.sscc(gcp, int(timezone.now().strftime("%j%H%M")) * 10 + n))


def _latest_lot(model, parties):
    """Viimeisin prosessin tuotteen erä, jonka jokin annetuista toimijoista on kirjannut: (tuote, erä, määrä) tai None."""
    from .models import EventKey
    gtins = {i.gtin: i for i in model.items.all()}
    for k in EventKey.objects.filter(event__party__in=parties).exclude(lot_key="").select_related("event").order_by("-event__event_time", "-id")[:200]:
        g, lot = k.lot_key.split("|", 1)
        if g in gtins:
            q = k.qty if k.qty is not None else 1
            return gtins[g], lot, int(q) if float(q).is_integer() else q
    return None


def _f(name, label, tech, help, value, input="text", options=None):
    """Lomakkeen kenttä: käytännön nimi, tekninen selitys (EPCIS/GS1) ja mitä kenttään laitetaan."""
    return {"name": name, "label": label, "tech": tech, "help": help, "value": value, "input": input, "options": options or []}


def step_example(model, step, user=None, values: dict | None = None) -> dict:
    """{"doc": EPCIS-dokumentti, "facts": [(otsikko, arvo), ...], "party": Party | None, "form": [kenttä, ...]}.

    values = lomakkeelta annetut arvot (kentän nimi -> arvo); puuttuvat täytetään esimerkkiarvoilla."""
    from django.utils.translation import gettext as _
    party = step_party(model, step)
    if party is None:
        return {"doc": None, "facts": [], "party": None, "form": []}
    v = {k: str(x).strip() for k, x in (values or {}).items() if str(x).strip()}
    now = timezone.localtime()
    items = list(model.items.select_related("owner", "contains"))
    own = [i for i in items if i.owner_id == party.id] or items
    by_gtin = {i.gtin: i for i in items}
    item = by_gtin.get(v.get("gtin")) or next((i for i in own if i.level == "consumer"), None) or (own[0] if own else None)
    shape = step_shape(step)
    biz, etype = shape["biz_step"], shape["event_type"]
    locs = list(Location.objects.filter(party=party, active=True).order_by("ext", "id"))
    loc = v.get("loc") if v.get("loc") in {lo.uri for lo in locs} else _location(party, user)
    lot = v.get("lot") or f"{now:%y%m%d}{party.gln[-3:]}"
    when = v.get("time") or now.strftime("%Y-%m-%dT%H:%M")
    t = now   # ilman annettua aikaa kirjaushetki tarkkuudella ms (sama sisältö = sama eventID)
    if v.get("time"):
        try:
            from datetime import datetime
            t = datetime.fromisoformat(when)
            t = timezone.make_aware(t) if timezone.is_naive(t) else t
        except ValueError:
            t = now
    t = timezone.localtime(t)
    ev = {"type": etype, "eventTime": t.isoformat(timespec="milliseconds"), "eventTimeZoneOffset": t.strftime("%z")[:3] + ":" + t.strftime("%z")[3:],
          "bizStep": biz, "readPoint": {"id": loc}, "bizLocation": {"id": loc}}
    if DISPOSITION.get(biz):
        ev["disposition"] = DISPOSITION[biz]
    form = [_f("time", _("Time of the event"), "eventTime + eventTimeZoneOffset (ISO 8601)",
               _("When the event happened. Usually the moment of recording; the time zone is added automatically."), when, "datetime"),
            _f("loc", _("Location"), "readPoint / bizLocation · GLN (414) + extension (254)",
               _("Where the event was done, e.g. the field parcel, packing house or store of the party of the step."), loc, "select",
               [(lo.uri, f"{lo.label} · {lo.gln}{'/' + lo.ext if lo.ext else ''}") for lo in locs] or [(loc, loc)])]

    def num(key, default):
        try:
            x = float(v.get(key, default).replace(",", "."))
            return int(x) if x.is_integer() else x
        except (AttributeError, ValueError):
            return default

    def qty(it: TradeItem, lot_code: str, n):
        q = {"epcClass": gs1.dl_lgtin(it.gtin, lot_code), "quantity": n}
        if it.level == "bulk":
            q["uom"] = "KGM"
        return q

    prod_opts = [(i.gtin, f"{i.label} · {i.gtin}") for i in items]

    def product_fields(prefix, it, lot_code, n, what):
        form.extend([
            _f(f"{prefix}gtin", _("Product") + what, "epcClass · GTIN (01)",
               _("Which product the event concerns. The products of the process are listed."), it.gtin if it else "", "select", prod_opts),
            _f(f"{prefix}lot", _("Lot") + what, "epcClass · lot (10)",
               _("The lot code printed on the pack or pallet label, e.g. the harvest date and field."), lot_code),
            _f(f"{prefix}qty", _("Quantity") + what, "quantity + uom (KGM = kg, empty = pieces)",
               _("How much: kilograms for a bulk product sold by weight, otherwise the number of packs."), str(n), "number")])

    ilmd = {}
    if item is not None:
        ilmd = {"cbvmda:harvestStartDate": now.date().isoformat()} if item.level == "bulk" else \
            {"cbvmda:bestBeforeDate": (now.date() + timedelta(days=item.shelf_days or 5)).isoformat()}
    n_default = 100 if item is not None and item.level == "bulk" else 24
    if etype == "TransformationEvent":
        # syöte: tuotteen sisältö, prosessin irtotuote tai osallisen irtotuote; viimeisenä sama tuote toisella erällä
        src = by_gtin.get(v.get("in_gtin")) or (item.contains if item is not None and item.contains else None) \
            or next((i for i in items if i.level == "bulk" and i != item), None) \
            or TradeItem.objects.filter(level="bulk", owner__gln__in=model.participants or []).first() or item
        if src is not None:
            in_lot = v.get("in_lot") or f"{now:%y%m%d}IN"
            ev["inputQuantityList"] = [qty(src, in_lot, num("in_qty", 100 if src.level == "bulk" else 24))]
            product_fields("in_", src, in_lot, ev["inputQuantityList"][0]["quantity"], " · " + _("input"))
        if item is not None:
            ev["outputQuantityList"] = [qty(item, lot, num("qty", n_default))]
            product_fields("", item, lot, ev["outputQuantityList"][0]["quantity"], " · " + _("output"))
            ev["ilmd"] = ilmd
    elif etype == "AggregationEvent":
        ev.update({"action": "ADD", "parentID": gs1.normalize(v["sscc"]) if v.get("sscc") else _sscc(party)})
        form.append(_f("sscc", _("Pallet (SSCC)"), "parentID · SSCC (00)",
                       _("The 18-digit code of the pallet label (SSCC). The contents below are added to this pallet."), ev["parentID"]))
        if item is not None:
            ev["childQuantityList"] = [qty(item, lot, num("qty", n_default))]
            product_fields("", item, lot, ev["childQuantityList"][0]["quantity"], "")
    else:
        ev["action"] = shape["action"]
        if biz in ("shipping", "receiving", "loading", "unloading"):
            ev["epcList"] = [gs1.normalize(v["sscc"]) if v.get("sscc") else _sscc(party)]
            form.append(_f("sscc", _("Pallet (SSCC)"), "epcList · SSCC (00)",
                           _("The 18-digit code of the pallet or roll cage label (SSCC) that is shipped or received."), ev["epcList"][0]))
            # lavan sisältö samaan tapahtumaan: lähetys liittyy erään ilman erillistä kokoamistapahtumaa
            last = _latest_lot(model, [party] + [p for p in [neighbour(model, step, -1)] if p])
            c_it = by_gtin.get(v.get("c_gtin")) or (last[0] if last else item)
            c_lot = v.get("c_lot", "") if values is not None else (last[1] if last else "")
            c_n = num("c_qty", last[2] if last else n_default)
            if c_it is not None and c_lot:
                ev["quantityList"] = [qty(c_it, c_lot, c_n)]
            form.extend([
                _f("c_gtin", _("Contents of the pallet: product"), "quantityList · epcClass · GTIN (01)",
                   _("What is on the pallet. When the product and lot are given, the shipment is linked to the lot without a separate pallet assembly event."),
                   c_it.gtin if c_it else "", "select", prod_opts),
                _f("c_lot", _("Contents of the pallet: lot"), "quantityList · epcClass · lot (10)",
                   _("The lot on the pallet. Leave empty if the contents were recorded in a pallet assembly step."), c_lot),
                _f("c_qty", _("Contents of the pallet: quantity"), "quantityList · quantity + uom",
                   _("How much of the lot is on the pallet: kilograms for a bulk product, otherwise the number of packs."), str(c_n), "number")])
        elif item is not None:
            ev["quantityList"] = [qty(item, lot, num("qty", n_default))]
            product_fields("", item, lot, ev["quantityList"][0]["quantity"], "")
        if biz == "commissioning" and ilmd:
            ev["ilmd"] = ilmd
    if etype == "TransactionEvent":
        po = v.get("po") or f"PO-{now:%y%m%d}-1"
        ev["bizTransactionList"] = [{"type": "po", "bizTransaction": f"urn:epcglobal:cbv:bt:{party.gln}:{po}"}]
        form.append(_f("po", _("Order number"), "bizTransactionList · type po",
                       _("The number of the purchase order or other business document the event belongs to."), po))
    others = [(p.gln, f"{p.name} · {p.gln}") for p in Party.objects.filter(gln__in=model.participants or []).exclude(pk=party.pk)]
    if biz == "shipping":
        to = Party.objects.filter(gln=v.get("dest")).first() or neighbour(model, step, +1)
        ev["sourceList"] = [{"type": "owning_party", "source": gs1.dl_pgln(party.gln)}]
        if to:
            ev["destinationList"] = [{"type": "owning_party", "destination": gs1.dl_pgln(to.gln)}]
        form.append(_f("dest", _("Receiver"), "destinationList · owning_party · party GLN (417)",
                       _("To whom the goods are sent. By default the party of the next step of the process."), to.gln if to else "", "select", others))
    elif biz == "receiving":
        frm = Party.objects.filter(gln=v.get("source")).first() or neighbour(model, step, -1)
        if frm:
            ev["sourceList"] = [{"type": "owning_party", "source": gs1.dl_pgln(frm.gln)}]
        ev["destinationList"] = [{"type": "owning_party", "destination": gs1.dl_pgln(party.gln)}]
        form.append(_f("source", _("Sender"), "sourceList · owning_party · party GLN (417)",
                       _("From whom the goods come. By default the party of the previous step of the process."), frm.gln if frm else "", "select", others))
    # erätiedot: esimerkin kentät ja vaiheen tarkistusten vaatimat
    if "ilmd" in ev:
        from chain import rules as R
        names = {k: str(lbl) for k, lbl in R.ILMD_FIELDS}
        try:
            from mobile.steps import required_ilmd
            need = required_ilmd(model, step)
        except Exception:   # mobiilisovellus ei ole käytössä
            need = []
        for k in list(dict.fromkeys(list(ev["ilmd"]) + need)):
            val = v.get(f"ilmd:{k}", ev["ilmd"].get(k, ""))
            if val:
                ev["ilmd"][k] = val
            else:
                ev["ilmd"].pop(k, None)
            form.append(_f(f"ilmd:{k}", names.get(k, k), f"ilmd · {k}",
                           _("Lot data (ILMD) stored with the lot when it is created.") + (" " + _("Required by the checks of the step.") if k in need else ""),
                           val, "date" if k.endswith("Date") else "text"))
        if not ev["ilmd"]:
            ev.pop("ilmd")
    from .capture import document
    facts = [("party", f"{party.name} · GLN {party.gln}"), ("location", loc), ("bizStep", biz), ("type", etype)]
    if item is not None:
        facts.append(("product", f"{item.label} · GTIN {item.gtin} · {lot}"))
    return {"doc": document([ev]), "facts": facts, "party": party, "form": form}

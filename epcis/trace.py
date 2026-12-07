# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Jäljitys ja alkuperän todentaminen EPCIS-tapahtumista.

Kuluttajaerä (GTIN + erä) on prosessin keskipiste:
  taaksepäin: TransformationEvent (pakkaus) -> syöte-erät (sadonkorjuu) -> tilan lavat (SSCC)
  eteenpäin: pakkaamon lavat -> tukun rullakot/sekalavat -> kaupat -> myynti ja hävikki
Pakkaustason muutos näkyy joka vaiheessa: irtomarja kg -> rasia -> laatikko -> lava -> rullakko -> hylly.
Sukupuu kootaan pelkistä tunnisteista; vaiheet, järjestys ja tarkistukset tulevat tuotteen prosessimallista (chain).
"""
from __future__ import annotations

from collections import defaultdict

from django.core.cache import cache
from django.db.models import Count, Max

from chain import engine
from core import cbv, gs1
from core.models import TradeItem

from .capture import item_for
from .models import Event, EventKey


def as_int(v) -> int:
    """Tapahtuman vapaamuotoinen arvo (esim. ILMD) kokonaisluvuksi; virheellinen arvo on 0, ei virhesivu."""
    try:
        return int(float(v or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def lot_key(gtin: str, lot: str) -> str:
    return f"{gs1.gtin14(gtin)}|{lot}"


def split_key(lk: str):
    g, lot = lk.split("|", 1)
    return g, lot


def _events_for(**kw):
    ids = EventKey.objects.filter(**kw).values("event_id")
    return list(Event.objects.filter(id__in=ids).select_related("party"))


def consumer_lots():
    """Prosessin erät: pakkauksen (TransformationEvent) tuotokset sekä käytössä olevan prosessimallin tuotteen erät,
    joista on mikä tahansa tapahtuma (esim. pelkät mobiilikirjaukset ilman muunnosta). Muunnoksen syötteeksi mennyt
    erä ei ole oma prosessinsa, vaan näkyy tuotoserän sukupuussa."""
    st = Event.objects.aggregate(m=Max("id"), n=Count("id"))
    ck = f"lots:{st['m']}-{st['n']}:{engine.stamp()}"
    hit = cache.get(ck)
    if hit is not None:
        return list(hit)
    out = _consumer_lots()
    cache.set(ck, out, 60)
    return list(out)


def _consumer_lots():
    out = set(EventKey.objects.filter(role="output", event__event_type="TransformationEvent").exclude(lot_key="")
              .values_list("lot_key", flat=True))
    gtins = set(TradeItem.objects.filter(process_models__status="active").values_list("gtin", flat=True))
    if gtins:
        consumed = set(EventKey.objects.filter(role="input", event__event_type="TransformationEvent").exclude(lot_key="")
                       .values_list("lot_key", flat=True))
        for lk in EventKey.objects.exclude(lot_key="").values_list("lot_key", flat=True).distinct():
            if lk not in consumed and split_key(lk)[0] in gtins:
                out.add(lk)
    return sorted(out)


def resolve_lots(ev: Event) -> list[str]:
    """Tapahtumaan liittyvät kuluttajaerät (monitorin 'Näytä prosessi')."""
    lks = set()
    for k in ev.keys.all():
        if k.lot_key:
            lks.add(k.lot_key)
        if k.kind == "sscc":
            for a in EventKey.objects.filter(key=k.key, role="parent", event__action="ADD").select_related("event"):
                for q in a.event.keys.filter(role="child").exclude(lot_key=""):
                    lks.add(q.lot_key)
    out, own = set(), set(consumer_lots())
    for lk in lks:
        if lk in own:
            out.add(lk)
        else:  # sadonkorjuuerä -> kuluttajaerät joihin se on pakattu
            for t in EventKey.objects.filter(lot_key=lk, role="input").values_list("event_id", flat=True):
                for o in EventKey.objects.filter(event_id=t, role="output").exclude(lot_key=""):
                    out.add(o.lot_key)
    return sorted(out)


def _units(item: TradeItem | None, qty, of_item: TradeItem | None) -> float:
    """Muunna määrä kuluttajayksiköiksi tuotehierarkian avulla."""
    q = float(qty or 0)
    if of_item and of_item.level == "case":
        return q * (of_item.contains_qty or 1)
    return q


def _field_label(uri: str) -> str:
    from core.models import Location
    lo = Location.by_uri(uri)
    return lo.label if lo else ""


def process(gtin: str, lot: str) -> dict:
    lk = lot_key(gtin, lot)
    st = Event.objects.aggregate(m=Max("id"), n=Count("id"))   # lukumäärä mukana: poisto muuttaa leiman
    stamp = f"{st['m']}-{st['n']}"
    from django.utils.translation import get_language
    ck = f"proc:{lk}:{stamp}:{engine.stamp()}:{get_language()}"
    hit = cache.get(ck)
    if hit:
        return hit
    data = _process(lk)
    cache.set(ck, data, 60)
    return data


def _outputs_of(lks) -> list[Event]:
    """Muunnokset (TransformationEvent), joiden tuotos on jokin annetuista eristä."""
    ids = EventKey.objects.filter(role="output", lot_key__in=list(lks), event__event_type="TransformationEvent").values("event_id")
    return list(Event.objects.filter(id__in=ids))


def _process(lk: str) -> dict:
    gtin, lot = split_key(lk)
    item = item_for(gtin)
    defn = engine.model_for(item)
    ev_lot = _events_for(lot_key=lk)
    transforms = [e for e in ev_lot if e.event_type == "TransformationEvent"
                  and any(k.role == "output" and k.lot_key == lk for k in e.keys.all())]
    # suorat syöte-erät ja niiden käyttö tässä erässä
    direct, direct_use = set(), defaultdict(float)
    for t in transforms:
        for k in t.keys.filter(role="input"):
            if k.lot_key:
                direct.add(k.lot_key)
                direct_use[k.lot_key] += float(k.qty or 0)
    # sukupuu taaksepäin usean muunnoksen läpi (esim. tuore -> pakaste -> jalostettu tuote)
    input_lks, input_use = set(direct), defaultdict(float, direct_use)
    frontier, seen_t = set(direct), {t.id for t in transforms}
    for _depth in range(8):
        if not frontier:
            break
        nxt = set()
        for t in _outputs_of(frontier):
            if t.id in seen_t:
                continue
            seen_t.add(t.id)
            for k in t.keys.filter(role="input"):
                if k.lot_key and k.lot_key not in input_lks:
                    nxt.add(k.lot_key)
                if k.lot_key:
                    input_use[k.lot_key] += float(k.qty or 0)
        input_lks |= nxt
        frontier = nxt
    ev_in = _events_for(lot_key__in=input_lks) if input_lks else []
    # raaka-aine-erien lavat (tilan lavat)
    farm_pallets = {k.key for e in ev_in if e.event_type == "AggregationEvent" and e.action == "ADD"
                    for k in e.keys.all() if k.role == "parent"}
    # tämän erän kuljetusyksiköt (lavat, rullakot) ja niiden sisäkkäiset yksiköt
    containers = {}
    for e in ev_lot:
        if e.event_type == "AggregationEvent" and e.action == "ADD":
            par = next((k.key for k in e.keys.all() if k.role == "parent"), None)
            if par:
                q = sum(float(k.qty or 0) for k in e.keys.all() if k.role == "child" and k.lot_key == lk)
                prev = containers.get(par)
                containers[par] = {"sscc": par, "stage": e.stage, "cases": q + (prev["cases"] if prev else 0),
                                   "time": min(e.event_time, prev["time"]) if prev else e.event_time, "party": e.party,
                                   "mixed": False}
    for par, c in containers.items():   # sekalava: lavalla on minkä tahansa lisäystapahtuman perusteella useamman erän tuotteita
        adds = EventKey.objects.filter(key=par, role="parent", event__action="ADD").values("event_id")
        lots = set(EventKey.objects.filter(role="child", event_id__in=adds).exclude(lot_key="").values_list("lot_key", flat=True))
        c["mixed"] = len(lots) > 1
    frontier = set(containers)
    for _depth in range(4):
        outer = EventKey.objects.filter(role="child", key__in=list(frontier), event__event_type="AggregationEvent",
                                        event__action="ADD").select_related("event", "event__party")
        nxt = set()
        for k in outer:
            par = next((x.key for x in k.event.keys.all() if x.role == "parent"), None)
            if par and par not in containers:
                containers[par] = {"sscc": par, "stage": k.event.stage, "cases": 0, "time": k.event.event_time,
                                   "party": k.event.party, "mixed": True}
                nxt.add(par)
        if not nxt:
            break
        frontier = nxt
    ev_cont = _events_for(key__in=list(farm_pallets | set(containers))) if (farm_pallets or containers) else []
    seen, events = set(), []
    for e in ev_in + ev_lot + ev_cont:
        if e.id not in seen:
            seen.add(e.id)
            events.append(e)
    # ketjun järjestys tulee prosessimallin vaiheista, ei kirjausajasta:
    # toimija voi kirjata myöhemmin kuin ketjussa sen jälkeen tuleva
    order = {st["key"]: i for i, st in enumerate(defn["steps"])}
    rank = {k: i for i, k in enumerate(cbv.STAGE_KEYS)}
    events.sort(key=lambda e: (order.get(engine.step_of(defn, e), len(order)), rank.get(e.stage, len(rank)), e.event_time, e.id))
    origin_steps = [st for st in defn["steps"] if st["kind"] == "origin"]

    # ---- vaiheittainen pakkaustaso ja määrät
    # ilman muunnosta erä on itse alkuperäerä (esim. pelkät mobiilikirjaukset)
    origin_events, origin_lks = (ev_in, input_lks) if transforms else (ev_lot, {lk})
    harvests = []
    for e in origin_events:
        if any(engine.matches(st, e) for st in origin_steps):
            ilmd = e.doc.get("ilmd", {})
            for k in e.keys.all():
                if k.lot_key in origin_lks and k.role == "quantity":
                    harvests.append({"event": e, "lot_key": k.lot_key, "lot": split_key(k.lot_key)[1], "kg": k.qty,
                                     "used": input_use.get(k.lot_key, 0) if transforms else k.qty, "ilmd": ilmd, "party": e.party,
                                     "field": _field_label(e.read_point) or ilmd.get("bg:fieldName") or "",
                                     "item": item_for(gs1.gtin_of(k.key))})
    harvests.sort(key=lambda h: h["event"].event_time)
    in_kg = sum(direct_use.values())
    out_units = 0.0
    for t in transforms:
        for k in t.keys.filter(role="output", lot_key=lk):
            out_units += _units(item, k.qty, item_for(gs1.gtin_of(k.key)))
    net_g = (item.consumer_item.net_g if item else 0) or 0
    out_kg = out_units * net_g / 1000.0
    case_item = TradeItem.objects.filter(contains=item.consumer_item if item else None, level="case").first() if item else None
    per_case = case_item.contains_qty if case_item else 1
    packer_pallets = [c for c in containers.values() if c["stage"] == "packer"]
    wh_cont = [c for c in containers.values() if c["stage"] == "wholesale"]
    stores = defaultdict(lambda: {"cases": 0.0, "stocked": 0.0, "sold": 0.0, "waste": 0.0, "party": None, "first": None, "last": None})
    sale_keys = {st["key"] for st in defn["steps"] if st["kind"] == "sale"}
    for e in ev_lot:
        if engine.step_of(defn, e) not in sale_keys:
            continue
        loc = e.biz_location
        s = stores[loc]
        s["party"] = e.party
        s["loc"] = loc
        for k in e.keys.all():
            if k.lot_key != lk:
                continue
            u = _units(item, k.qty, item_for(gs1.gtin_of(k.key)))
            if e.biz_step == "stocking":
                s["stocked"] += u
            elif e.biz_step == "retail_selling":
                s["sold"] += u
                s["last"] = e.event_time
            elif e.biz_step == "destroying":
                s["waste"] += u
        s["first"] = min(s["first"], e.event_time) if s["first"] else e.event_time
    from core.models import Location
    store_rows = []
    for loc, s in stores.items():
        lo = Location.objects.filter(gln=gs1.gln_of(loc) or "-").first()
        s["name"] = lo.label if lo else (s["party"].name if s["party"] else loc)
        s["city"] = s["party"].city if s["party"] else ""
        store_rows.append(s)
    store_rows.sort(key=lambda s: -s["stocked"])
    from passport.models import Scan
    scans = Scan.objects.filter(gtin=gtin, lot=lot)
    ilmd = transforms[0].doc.get("ilmd", {}) if transforms else {}

    by_stage = defaultdict(list)
    for e in events:
        by_stage[e.stage or "other"].append(e)
    flow = {
        "producer": {"kg": sum(h["kg"] or 0 for h in harvests), "used_kg": in_kg, "lots": len(harvests),
                     "crates": sum(as_int(h["ilmd"].get("bg:crateCount")) for h in harvests),
                     "pallets": len(farm_pallets)},
        "packer": {"in_kg": in_kg, "units": out_units, "out_kg": out_kg, "cases": out_units / per_case if per_case else 0,
                   "per_case": per_case, "pallets": len(packer_pallets)},
        "wholesale": {"pallets_in": len(packer_pallets), "carriers": len(wh_cont),
                      "mixed": sum(1 for c in wh_cont if c["mixed"]), "cases": sum(c["cases"] for c in wh_cont)},
        "retail": {"stores": len(store_rows), "stocked": sum(s["stocked"] for s in store_rows),
                   "sold": sum(s["sold"] for s in store_rows), "waste": sum(s["waste"] for s in store_rows)},
        "consumer": {"scans": scans.count(), "cities": scans.values("city").distinct().count()},
    }
    reached = [s for s in cbv.STAGE_KEYS if by_stage.get(s)]
    if flow["consumer"]["scans"]:
        reached.append("consumer")
    data = {
        "lot_key": lk, "gtin": gtin, "lot": lot, "item": item, "case_item": case_item,
        "events": events, "by_stage": dict(by_stage), "transforms": transforms, "harvests": harvests,
        "farm_pallets": sorted(farm_pallets), "containers": list(containers.values()), "stores": store_rows,
        "flow": flow, "ilmd": ilmd, "reached": reached,
        "best_before": ilmd.get("cbvmda:bestBeforeDate") or ilmd.get("cbvmda:itemExpirationDate"),
        "packed_at": transforms[0].event_time if transforms else None,
        "producers": list({h["party"].id: h["party"] for h in harvests if h["party"]}.values()),
    }
    data["model"] = defn
    data["steps"] = engine.assign(defn, events, flow["consumer"]["scans"])
    data["checks"] = verify(data)
    data["status"] = engine.overall(data["checks"])
    return data


# ------------------------------------------------------------------ todentaminen
def shared_lots(d: dict) -> list[dict]:
    """Muut kuluttajaerät, joihin samoja raaka-aine-eriä on käytetty; ne voivat kuulua eri prosessiin."""
    origin = [h["lot_key"] for h in d["harvests"]]
    if not origin:
        return []
    tids = EventKey.objects.filter(role="input", lot_key__in=origin).values("event_id")
    outs = sorted(set(EventKey.objects.filter(event_id__in=tids, role="output").exclude(lot_key="").exclude(lot_key=d["lot_key"])
                      .values_list("lot_key", flat=True)))
    out = []
    for lk in outs:
        g, lot = split_key(lk)
        it = item_for(g)
        out.append({"gtin": g, "lot": lot, "item": it, "model": engine.model_for(it)})
    return out


def verify(d: dict) -> list[dict]:
    """Erän tarkistukset prosessimallin säännöistä (chain.rules)."""
    return engine.run_rules(d["model"], d)


def stage_pips(d: dict) -> list[dict]:
    return engine.pips(d)


UOM = {"KGM": "kg", "GRM": "g", "LTR": "l", "": ""}


def packaging(d: dict) -> list[dict]:
    """Miten tunnistettu yksikkö muuttuu prosessin vaiheissa: yksi solmu per prosessimallin vaihe.

    Solmun rivit tulevat vaiheen tapahtumien tunnisteista: tuote + erä määrineen (sisään ja ulos
    muunnoksessa) ja kuljetusyksiköt (SSCC). Saman erän määrä lasketaan vaiheessa kerran (suurin
    tapahtumakohtainen määrä), jotta lähetys ja vastaanotto eivät kahdenna sitä."""
    from django.utils.translation import gettext as _
    levels = dict(TradeItem.LEVELS)
    out = []
    for s in d["steps"]:
        node = {"key": s["key"], "label": s["label"], "icon": s["icon"], "color": s["color"], "state": s["state"],
                "n": s["n"], "lines": [], "ids": []}
        if s["kind"] == "consumer":
            node["lines"] = [{"qty": s["n"], "unit": "", "what": _("consumer scans")}]
            node["ids"] = ["GS1 Digital Link"]
            out.append(node)
            continue
        per = defaultdict(float)          # (suunta, erä, yksikkö) -> suurin määrä yhdessä tapahtumassa
        ssccs, ids = set(), []
        for e in s["events"]:
            ev = defaultdict(float)
            for k in e.keys.all():
                if k.kind == "sscc":
                    ssccs.add(k.key)
                    continue
                if not k.lot_key and k.kind != "sgtin":
                    continue
                way = "in" if k.role == "input" else "out"
                lk = k.lot_key or k.key
                ev[(way, lk, k.uom)] += k.qty if k.qty is not None else 1
                kind = {"lgtin": "GTIN + " + _("lot"), "sgtin": "SGTIN"}.get(k.kind)
                if k.uom in ("KGM", "GRM"):
                    kind = "LGTIN · " + UOM[k.uom]
                if kind and kind not in ids:
                    ids.append(kind)
            for key, q in ev.items():
                per[key] = max(per[key], q)
        for (way, lk, uom), q in sorted(per.items(), key=lambda x: (x[0][0] != "in", x[0][1])):
            g = lk.split("|")[0] if "|" in lk else gs1.gtin_of(lk)
            it = item_for(g) if g else None
            node["lines"].append({"qty": q, "unit": UOM.get(uom, uom.lower()), "in": way == "in",
                                  "what": f"{it.label} · {levels.get(it.level, it.level)}" if it else g or lk,
                                  "lot": lk.split("|")[1] if "|" in lk else ""})
        if ssccs:
            node["lines"].append({"qty": len(ssccs), "unit": "", "what": _("logistic units (SSCC)")})
            ids.append("SSCC (00)")
        node["ids"] = ids
        out.append(node)
    return out

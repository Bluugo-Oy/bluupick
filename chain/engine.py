# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Prosessimallin soveltaminen erään: mallin valinta, tapahtumien kohdistus vaiheisiin ja tarkistukset.

Malli käsitellään tavallisena sanakirjana (definition), jotta sama koodi toimii tietokannan mallille,
toisesta järjestelmästä tulleelle mallille ja oletusmallille (tuote ilman käytössä olevaa prosessia).
Tapahtuma kuuluu ensimmäiseen vaiheeseen, jonka ehdot (vaiheen toimija, bizStep, tapahtumatyyppi)
se täyttää. Järjestys tulee mallista, ei kirjausajasta.
"""
from __future__ import annotations

from django.db.models import Max
from django.utils.translation import gettext as _

from core import cbv
from core.i18n import L, loc

from . import rules as R

# Oletusmalli: ketjun vaiheet sellaisinaan ja tuotteesta riippumattomat tarkistukset.
FALLBACK = {
    "code": "default", "version": 0, "status": "active", "items": [], "participants": [],
    "name": L("Default process", "Oletusprosessi", "Standardprocess", "Standardprozess"),
    "steps": [
        {"key": "origin", "kind": "origin", "stages": ["producer"], "biz_steps": ["commissioning"], "icon": "fa-seedling", "color": "#199e70",
         "name": L("Origin", "Alkuperä", "Ursprung", "Herkunft")},
        {"key": "producer", "kind": "logistics", "stages": ["producer"], "icon": "fa-pallet", "color": "#199e70",
         "name": L("Producer", "Tuottaja", "Producent", "Erzeuger")},
        {"key": "processing", "kind": "transform", "stages": ["packer"], "icon": "fa-boxes-packing", "color": "#3987e5",
         "name": L("Processing", "Jalostus", "Förädling", "Verarbeitung")},
        {"key": "logistics", "kind": "logistics", "stages": ["wholesale"], "icon": "fa-truck-fast", "color": "#d55181",
         "name": L("Logistics", "Logistiikka", "Logistik", "Logistik")},
        {"key": "retail", "kind": "sale", "stages": ["retail"], "icon": "fa-store", "color": "#c98500",
         "name": L("Retail", "Kauppa", "Butik", "Einzelhandel")},
        {"key": "consumer", "kind": "consumer", "required": False, "icon": "fa-mobile-screen", "color": "#9085e9",
         "name": L("Consumer", "Kuluttaja", "Konsument", "Verbraucher")},
    ],
    "rules": [
        {"key": "gln", "rule_type": "parties_identified", "severity": "warn"},
        {"key": "chain", "rule_type": "handover", "severity": "warn"},
        {"key": "cold", "rule_type": "temperature", "severity": "warn"},
        {"key": "hash", "rule_type": "integrity", "severity": "fail"},
    ],
}

STEP_DEFAULTS = {"kind": "other", "icon": "fa-circle", "color": "#3987e5", "party": "", "stages": [], "biz_steps": [], "event_types": [], "next": [],
                 "next_colors": {}, "required": True, "consumer_visible": False, "consumer_label": {}}


def _norm(defn: dict) -> dict:
    defn = dict(defn)
    defn["steps"] = [{**STEP_DEFAULTS, **s} for s in defn.get("steps", [])]
    defn["rules"] = [{"severity": "warn", "public": True, "params": {}, **r} for r in defn.get("rules", [])]
    return defn


def definition(m) -> dict:
    """Tietokannan malli sanakirjaksi (sama muoto kuin vienti-JSON)."""
    return _norm({
        "code": m.code, "version": m.version, "status": m.status, "name": m.name,
        "description": m.description, "participants": list(m.participants or []),
        "items": sorted(m.items.values_list("gtin", flat=True)),
        "steps": [{"key": s.key, "name": s.name, "kind": s.kind, "icon": s.icon, "color": s.color, "party": s.party, "stages": s.stages,
                   "biz_steps": s.biz_steps, "event_types": s.event_types, "next": list(s.next or []), "next_colors": dict(s.next_colors or {}),
                   "required": s.required,
                   "consumer_visible": s.consumer_visible, "consumer_label": s.consumer_label} for s in m.steps.all()],
        "rules": [{"key": r.key, "rule_type": r.rule_type, "params": r.params, "severity": r.severity, "public": r.public}
                  for r in m.rules.all()],
    })


def fallback() -> dict:
    return _norm(FALLBACK)


def model_for(item):
    """Lopputuotteen käytössä oleva prosessimalli, muuten oletusmalli."""
    from .models import ProcessModel
    if item is None:
        return fallback()
    ci = item.consumer_item
    m = ProcessModel.objects.filter(items=ci, status="active").order_by("-version").first()
    return definition(m) if m else fallback()


def model_glns(m) -> set:
    """Prosessiin kuuluvat toimijat: osalliset ja vaiheiden toimijat. Käyttäjä, jonka toimija on mukana
    yhdessäkin vaiheessa, näkee koko prosessin."""
    return set(m.participants or []) | {s.party for s in m.steps.all() if s.party}


def stamp() -> str:
    """Välimuistiavaimen osa: muuttuu, kun mitä tahansa mallia muokataan."""
    from .models import ProcessModel
    m = ProcessModel.objects.aggregate(m=Max("updated"))["m"]
    return str(int(m.timestamp() * 1000)) if m else "0"


def matches(s: dict, e) -> bool:
    """Vaiheen toimija (GLN) on tarkin ehto; vanhoissa malleissa rajaus voi olla toimijan vaiheella."""
    return ((not s.get("party") or (e.party is not None and e.party.gln == s["party"]))
            and (not s.get("stages") or e.stage in ([s["stages"]] if isinstance(s["stages"], str) else s["stages"]))
            and (not s.get("biz_steps") or e.biz_step in s["biz_steps"])
            and (not s.get("event_types") or e.event_type in s["event_types"]))


def step_of(defn: dict, e) -> str | None:
    for s in defn["steps"]:
        if s["kind"] != "consumer" and matches(s, e):
            return s["key"]
    return None


def assign(defn: dict, events, scans: int = 0) -> list[dict]:
    """Vaiheet tapahtumineen. Puuttuva pakollinen vaihe on tila "odottaa kirjausta", ei poikkeama."""
    groups = {s["key"]: [] for s in defn["steps"]}
    other = []
    for e in events:
        k = step_of(defn, e)
        (groups[k] if k else other).append(e)
    # lavan kokoaminen (AggregationEvent ADD) kuuluu siihen vaiheeseen, jonka tapahtumassa sama toimija käsittelee lavaa
    # (esim. mobiilin lähetys: ensin lava + erät, sitten lähetys). Päätellään SSCC:stä, ei ajasta.
    if other:
        carrier = {}
        for key, evs in groups.items():
            for e in evs:
                for u in list(e.doc.get("epcList") or []) + ([e.doc["parentID"]] if e.doc.get("parentID") else []):
                    carrier.setdefault((u, e.party_id), key)
        rest = []
        for e in other:
            k = carrier.get((e.doc.get("parentID"), e.party_id)) if e.event_type == "AggregationEvent" and e.action == "ADD" else None
            (groups[k] if k else rest).append(e)
        other = rest
    out = []
    for s in defn["steps"]:
        evs = groups[s["key"]]
        done = bool(evs) or (s["kind"] == "consumer" and scans > 0)
        parties = list({e.party.id: e.party for e in evs if e.party}.values())
        out.append({**s, "label": loc(s["name"]) or s["key"], "events": evs, "n": len(evs) if s["kind"] != "consumer" else scans,
                    "parties": parties, "state": "done" if done else ("pending" if s["required"] else "optional"),
                    "alert": any(e.temp_alert for e in evs)})
    # haarautuva malli: vaihe, joka ei ole erän kuljetulla reitillä, on ohitettu eikä odota kirjausta
    done = {s["key"] for s in out if s["state"] == "done"}
    dest_of = {k: {e.dest_gln for e in evs if getattr(e, "dest_gln", "")} for k, evs in groups.items()}
    taken, live = route(defn["steps"], done, dest_of)
    for s in out:
        s["taken"] = taken.get(s["key"], [])
        if s["state"] != "done" and s["key"] not in ("_other", "_recall") and s["key"] not in live:
            s["state"] = "skipped"
    last_done = max((i for i, s in enumerate(out) if s["state"] == "done"), default=-1)
    if last_done >= 0 and out[last_done]["kind"] != "consumer":
        out[last_done]["state"] = "current"
    recalls = [e for e in other if getattr(e, "disposition", "") == "recalled"]   # takaisinvetosanoma on oma vaiheensa, ei poikkeama
    other = [e for e in other if getattr(e, "disposition", "") != "recalled"]
    if recalls:
        out.append({**STEP_DEFAULTS, "key": "_recall", "label": _("Recall"), "kind": "other",
                    "icon": "fa-triangle-exclamation", "color": "#e53935", "events": recalls, "n": len(recalls),
                    "parties": list({e.party.id: e.party for e in recalls if e.party}.values()), "state": "done",
                    "alert": False, "required": False})
    if other:
        out.append({**STEP_DEFAULTS, "key": "_other", "label": _("Events outside the process model"), "kind": "other",
                    "icon": "fa-circle-question", "color": "#90a4ae", "events": other, "n": len(other),
                    "parties": list({e.party.id: e.party for e in other if e.party}.values()), "state": "unexpected",
                    "alert": any(e.temp_alert for e in other), "required": False})
    return out


def run_rules(defn: dict, d: dict) -> list[dict]:
    step_events = {s["key"]: s["events"] for s in d["steps"]}
    ctx = {"d": d, "item": d["item"], "events": d["events"], "step_events": step_events,
           "step_names": {s["key"]: s["label"] for s in d["steps"]},
           "has_transform_step": any(s["kind"] == "transform" for s in defn["steps"])}
    out = []
    for r in defn["rules"]:
        c = R.evaluate(r, ctx)
        if c:
            out.append(c)
    return out


def overall(checks: list[dict]) -> str:
    worst = "ok"
    for c in checks:
        if c["status"] == "fail":
            return "fail"
        if c["status"] == "warn":
            worst = "warn"
    return worst


def pips(d: dict) -> list[dict]:
    """Vaihesirut erän reitiltä: ohitetut (kuljetun reitin ulkopuoliset) vaiheet jäävät pois."""
    return [{"key": s["key"], "label": s["label"], "icon": s["icon"], "color": s["color"], "n": s["n"],
             "state": {"pending": "future", "optional": "future", "unexpected": "done"}.get(s["state"], s["state"]),
             "alert": s["alert"] and any(c["rule_type"] == "temperature" and c["status"] not in ("ok", "na") for c in d["checks"])}
            for s in d["steps"] if s["state"] != "skipped"]


def journey(d: dict) -> list[dict]:
    """Marjapassin matka: prosessimallin vaiheet, joissa on valittu "Näytetään kuluttajalle", mallin järjestyksessä.
    Nimi on vaiheen nimi; kuluttajalle kirjoitettu teksti näytetään sen alla. Kirjaamaton vaihe näkyy odottavana."""
    out = []
    for s in d["steps"]:
        if not s.get("consumer_visible") or s["key"] == "_other" or s["state"] == "skipped":
            continue
        evs = s["events"]
        done = bool(evs) or s["state"] == "done"
        first = evs[0] if evs else None
        temps = [e.summary for e in evs if e.has_sensor]
        out.append({"key": s["key"], "label": s["label"], "note": loc(s.get("consumer_label")), "icon": s["icon"], "color": s["color"],
                    "done": done, "stage": first.stage if first else "", "date": first.event_time if first else None,
                    "party": first.party if first else None,
                    "temp_range": (min(t.get("temp_min", t.get("temp_max", 0)) for t in temps), max(t.get("temp_max", t.get("temp_min", 0)) for t in temps))
                    if temps and s["kind"] == "logistics" else None})
    return out


def stage_label(stage: str) -> str:
    return str(cbv.STAGE_INFO.get(stage, {}).get("label", stage))


# ------------------------------------------------------------------ reitti: haarautuvat ja yhtyvät vaiheet
def edges(steps) -> dict:
    """Vaiheesta seuraaviin vaiheisiin. Tyhjä next = järjestyksessä seuraava vaihe (suora ketju kuten ennen);
    monta = haara (esim. tukusta terminaaliin tai suoraan kauppaan). Samaan vaiheeseen voi tulla monesta (yhtymä)."""
    keys = [s["key"] for s in steps]
    out = {}
    for i, s in enumerate(steps):
        nx = [k for k in dict.fromkeys(s.get("next") or []) if k in keys and k != s["key"]]
        out[s["key"]] = nx or ([keys[i + 1]] if i + 1 < len(keys) else [])
    return out


def reach(E: dict, start, taken: dict | None = None) -> set:
    """Vaiheet, joihin päästään annetuista vaiheista. Haarassa, jonka kuljettu suunta tiedetään, seurataan vain sitä."""
    seen, stack = set(), list(start)
    while stack:
        k = stack.pop()
        if k in seen or k not in E:
            continue
        seen.add(k)
        stack.extend((taken or {}).get(k) or E[k])
    return seen


def _starts(E: dict) -> list:
    has_pred = {b for nx in E.values() for b in nx}
    return [k for k in E if k not in has_pred] or list(E)[:1]


def route(steps: list[dict], done: set, dest_of: dict) -> tuple[dict, set]:
    """Kuljettu reitti tunnisteista, ei ajasta. Palauttaa (haara -> valitut seuraavat vaiheet, reitillä olevat vaiheet).

    Haarassa suunta tulee ensisijaisesti lähetyksen vastaanottajasta: haaravaiheen tapahtuman vastaanottaja (GLN)
    on jonkin seuraavan vaiheen toimija. Muuten suunta on valittu, jos haaran oma osa (vaiheet, joihin muista
    suunnista ei päästä) on kirjattu. Erä voi jakautua (osa terminaaliin, osa suoraan kauppaan): silloin
    molemmat suunnat ovat kuljettuja. Haara, jonka suuntaa ei vielä tiedetä, pitää kaikki suunnat auki."""
    E = edges(steps)
    party = {s["key"]: s.get("party") or "" for s in steps}
    taken = {}
    for k, nx in E.items():
        if len(nx) < 2:
            continue
        dests = dest_of.get(k) or set()
        ch = {x for x in nx if party[x] and party[x] in dests}
        for x in nx:
            if x in ch:
                continue
            others = reach(E, [y for y in nx if y != x])
            own = reach(E, [x]) - others
            if (x in done and x not in others) or (own & done):
                ch.add(x)
        if ch:
            taken[k] = [x for x in nx if x in ch]
    return taken, reach(E, _starts(E), taken)


def next_parties(steps: list[dict], key: str) -> list[str]:
    """Seuraavien vaiheiden toimijat (GLN): saman toimijan ja toimijattomat vaiheet ohitetaan."""
    E = edges(steps)
    party = {s["key"]: s.get("party") or "" for s in steps}
    me, out, seen, queue = party.get(key, ""), [], set(), list(E.get(key, []))
    while queue:
        k = queue.pop(0)
        if k in seen:
            continue
        seen.add(k)
        if party[k] and party[k] != me:
            if party[k] not in out:
                out.append(party[k])
        else:
            queue.extend(E[k])
    return out


def prev_parties(steps: list[dict], key: str) -> list[str]:
    """Edellisten vaiheiden toimijat (GLN), kuten next_parties taaksepäin."""
    E = edges(steps)
    back = {k: [a for a, nx in E.items() if k in nx] for k in E}
    party = {s["key"]: s.get("party") or "" for s in steps}
    me, out, seen, queue = party.get(key, ""), [], set(), list(back.get(key, []))
    while queue:
        k = queue.pop(0)
        if k in seen:
            continue
        seen.add(k)
        if party[k] and party[k] != me:
            if party[k] not in out:
                out.append(party[k])
        else:
            queue.extend(back[k])
    return out


def flow_edges(steps: list[dict]) -> list[dict]:
    """Prosessinäkymän yhdysviivat: kuljettu (on) tai käyttämätön reitti. Mallissa annettu viivan väri (valinnaisen reitin
    korostus) kulkee mukana."""
    E = edges([s for s in steps if s["key"] != "_other"])
    st = {s["key"]: s for s in steps}
    out = []
    for a, nx in E.items():
        tk = st[a].get("taken")
        for b in nx:
            on = st[a]["state"] != "skipped" and st[b]["state"] != "skipped" and (not tk or b in tk)
            e = {"a": a, "b": b, "on": on}
            c = (st[a].get("next_colors") or {}).get(b)
            if c:
                e["color"] = c
            out.append(e)
    return out


# ------------------------------------------------------------------ tapahtuman kohde prosesseissa
def target_index() -> dict:
    """Käytössä olevien prosessien tuotteet (GTIN -> mallit) ja osalliset (malli -> GLN:t)."""
    from .models import ProcessModel
    items, parties = {}, {}
    for m in ProcessModel.objects.filter(status="active").prefetch_related("items"):
        parties[m.pk] = set(m.participants or [])
        for it in m.items.all():
            items.setdefault(it.gtin, set()).add(m.pk)
    return {"items": items, "parties": parties}


def event_gtins(e) -> set:
    """Tapahtuman tuotteet: suoraan tunnisteista sekä SSCC:n sisällöstä (lavan koonti), laatikosta myös sisältö."""
    from core import gs1
    from core.models import TradeItem
    from epcis.models import EventKey
    gtins, ssccs = set(), set()
    for key, kind, lk in EventKey.objects.filter(event=e).values_list("key", "kind", "lot_key"):
        g = gs1.gtin_of(key) or (lk.split("|")[0] if lk else None)
        if g:
            gtins.add(gs1.gtin14(g))
        elif kind == "sscc":
            ssccs.add(key)
    for agg in EventKey.objects.filter(key__in=ssccs, role="parent", event__action="ADD").select_related("event"):
        doc = agg.event.doc
        for uri in [q.get("epcClass", "") for q in doc.get("childQuantityList", [])] + list(doc.get("childEPCs", [])):
            g = gs1.gtin_of(uri)
            if g:
                gtins.add(gs1.gtin14(g))
    for it in TradeItem.objects.filter(gtin__in=gtins, level="case", contains__isnull=False).select_related("contains"):
        gtins.add(it.contains.gtin)
    return gtins


def target_problem(e, idx: dict) -> str | None:
    """Miksi tapahtuma ei kohdistu mihinkään prosessiin (None = kohde löytyi).
    Prosessiin kuuluu tapahtuma, jonka tuote on prosessin tuotteissa ja kirjaaja prosessin osallinen."""
    gtins = event_gtins(e)
    models = set()
    for g in gtins:
        models |= idx["items"].get(g, set())
    if gtins and not models:
        return _("Target not found: product %(g)s is not in any process.") % {"g": ", ".join(sorted(gtins))}
    if e.party is None:
        return _("Target not found: the party of the location is not known.")
    cand = models if gtins else set(idx["parties"])
    if not any(e.party.gln in idx["parties"].get(m, ()) for m in cand):
        return _("Target not found: %(p)s is not a participant of the process.") % {"p": e.party.name}
    return None


def event_usage(participants, items) -> dict:
    """Prosessin osallisten EPCIS-sanomat prosessin tuotteista: {"items": {gtin: n}, "parties": {gln: n}}.
    Rakentaja ei anna poistaa toimija-tuote-riviä, jolla on sanomia, ennen kuin sanomat on poistettu."""
    from core import gs1
    from epcis.models import EventKey
    items = {gs1.gtin14(g) for g in items or []}
    seen, by_item, by_party = set(), {}, {}
    if not items or not participants:
        return {"items": by_item, "parties": by_party}
    rows = EventKey.objects.filter(event__party__gln__in=list(participants)).exclude(kind="sscc") \
        .values_list("event_id", "event__party__gln", "key", "lot_key")
    for ev, gln, key, lk in rows:
        g = gs1.gtin_of(key)
        hit = {gs1.gtin14(g)} if g else set()
        if lk:
            hit.add(lk.split("|")[0])
        for gt in hit & items:
            if (ev, gt) not in seen:
                seen.add((ev, gt))
                by_item[gt] = by_item.get(gt, 0) + 1
        if hit & items and (ev, gln) not in seen:
            seen.add((ev, gln))
            by_party[gln] = by_party.get(gln, 0) + 1
    return {"items": by_item, "parties": by_party}

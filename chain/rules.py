# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Tarkistusten sääntökirjasto. Säännöt ovat tuotteesta riippumattomia: malli kytkee ne vaiheisiin parametreilla.

Jokainen sääntötyyppi palauttaa (tulos, selite). Tulos on
  ok     – ehto täyttyy
  na     – ei arvioitavaa (esim. vaiheessa ei vielä ole tapahtumia; kirjaus voi tulla myöhemmin)
  bad    – ehto ei täyty; tila tulee säännön vakavuudesta (warn / fail)
  minor  – puute, joka on aina vain huomio (warn)
Ajasta ei päätellä mitään: säännöt katsovat tunnisteita, määriä, vaiheita ja tapahtumien sisältöä.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from core import gs1


@dataclass
class Param:
    name: str
    kind: str            # step, steps, number, text, list, ilmd, stage, bizstep, bizsteps
    label: object
    default: object = None
    hint: object = ""    # rakentajassa kentän alla: mitä kenttään kirjoitetaan
    example: str = ""    # kentän esimerkkiarvo (placeholder)


# Erätietokentät (ILMD), jotka rakentaja tarjoaa pudotusvalikossa: GS1 CBV:n master data -attribuutit
# ja järjestelmän omat (bg:), joita mobiilinäytöt kirjoittavat. Lisäksi valikossa näkyvät kirjatuista sanomista löytyvät.
ILMD_FIELDS = [
    ("cbvmda:harvestStartDate", _l("Harvest start date")), ("cbvmda:harvestEndDate", _l("Harvest end date")),
    ("cbvmda:bestBeforeDate", _l("Best before date")), ("cbvmda:itemExpirationDate", _l("Expiry date")),
    ("cbvmda:countryOfOrigin", _l("Country of origin")), ("cbvmda:farmList", _l("Farms")),
    ("bg:fieldParcelID", _l("Field parcel ID")), ("bg:fieldName", _l("Field name")), ("bg:variety", _l("Variety")),
    ("bg:qualityClass", _l("Quality class")), ("bg:brix", _l("Sugar content °Brix")), ("bg:packingDate", _l("Packing date")),
    ("bg:crateCount", _l("Number of crates")), ("bg:pickers", _l("Pickers")),
]


def ilmd_options() -> list[dict]:
    """Pudotusvalikon kentät: tunnetut + kirjatuista sanomista löytyneet (uusimmat 2000 erän luovaa tapahtumaa)."""
    from epcis.models import Event
    known = {k: str(v) for k, v in ILMD_FIELDS}
    seen = set()
    for doc in Event.objects.filter(doc__has_key="ilmd").order_by("-id").values_list("doc", flat=True)[:2000]:
        seen.update(k for k in (doc.get("ilmd") or {}) if isinstance(k, str))
    return [{"key": k, "label": v} for k, v in known.items()] + [{"key": k, "label": ""} for k in sorted(seen - set(known))]


@dataclass
class RuleType:
    key: str
    label: object
    help: object
    icon: str
    fn: Callable
    params: list = field(default_factory=list)
    scope: str = "main"   # main = vain pääprosessi, both = myös sisäinen prosessi


def _fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _step_events(ctx, key):
    return ctx["step_events"].get(key, []) if key else ctx["events"]


# ------------------------------------------------------------------ sääntötyypit
def origin(ctx, p):
    d = ctx["d"]
    hs = d["harvests"]
    if ctx.get("has_transform_step", True) and not d["transforms"]:
        return "bad", _("No packing event (TransformationEvent) found for this lot.")
    if not hs:
        return "bad", _("The packed lot has no harvest event: origin cannot be shown.")
    need = p.get("required_ilmd") or []
    stage = p.get("producer_stage") or ""
    missing = [h for h in hs if any(not h["ilmd"].get(f) for f in need) or not h["party"] or (stage and h["party"].stage != stage)]
    if missing:
        return "minor", _("A harvest event lacks the harvest date or a registered producer GLN.")
    names = ", ".join(sorted({h["party"].name for h in hs}))
    return "ok", _("Harvest recorded by %(p)s with harvest date, field and producer GLN.") % {"p": names}


def parties_identified(ctx, p):
    unknown = [e for e in ctx["events"] if not e.party]
    if unknown:
        return "bad", _("%(n)s events come from a location that is not in the GLN registry.") % {"n": len(unknown)}
    return "ok", _("Every event location resolves to a registered GLN (AI 414) and party (AI 417).")


def mass_balance(ctx, p):
    from epcis.models import EventKey
    d = ctx["d"]
    f = d["flow"]["packer"]
    if not (f["in_kg"] > 0 and d["item"]):
        return None
    limit = float(p.get("max_ratio") or 1.0)
    for h in d["harvests"]:
        used_total = sum(float(k.qty or 0) for k in EventKey.objects.filter(lot_key=h["lot_key"], role="input"))
        if h["kg"] and used_total > float(h["kg"]) * 1.001:
            return "bad", _("More has been packed from harvest lot %(lot)s (%(used)s kg) than was harvested (%(kg)s kg).") % {
                "lot": h["lot"], "used": _fmt(used_total), "kg": _fmt(h["kg"])}
    ratio = f["out_kg"] / f["in_kg"]
    if ratio > limit:
        return "bad", _("Packed weight is %(p)s %% of the harvested input: berries of unknown origin may have been added.") % {"p": f"{ratio * 100:.0f}"}
    return "ok", _("Packed %(o)s kg from %(i)s kg harvested berries (yield %(p)s %%).") % {
        "o": _fmt(f["out_kg"]), "i": _fmt(f["in_kg"]), "p": f"{ratio * 100:.0f}"}


def handover(ctx, p):
    shipped, received = {}, set()
    for e in _step_events(ctx, None):
        for k in e.keys.all():
            if k.kind == "sscc":
                if e.biz_step == "shipping":
                    shipped[k.key] = e
                elif e.biz_step == "receiving":
                    received.add(k.key)
    open_ = [s for s in shipped if s not in received]
    if open_:  # vastaanotto voidaan kirjata myöhemmin: avoin lähetys ei ole poikkeama
        return "na", _("%(n)s shipped logistic units (SSCC) are waiting for the receiving record.") % {"n": len(open_)}
    return "ok", _("Every shipped pallet and roll cage (%(n)s SSCC) was received by the next party.") % {"n": len(shipped)}


def temperature(ctx, p):
    from epcis.capture import FRESH_LIMIT, FROZEN_LIMIT
    item = ctx["item"]
    keys = p.get("steps") or []
    evs = [e for k in keys for e in ctx["step_events"].get(k, [])] if keys else ctx["events"]
    max_c = p.get("max_c")
    if max_c not in (None, ""):
        lim = float(max_c)
        alerts = [e for e in evs if e.has_sensor and e.summary.get("temp_max", lim) > lim]
    elif item and item.temp_class == "unknown":
        return "na", _("The storage temperature of the product is not known: give the rule a temperature limit.")
    else:
        lim = FROZEN_LIMIT if item and item.temp_class == "frozen" else FRESH_LIMIT
        alerts = [e for e in evs if e.temp_alert]
    sensors = [e for e in evs if e.has_sensor]
    if alerts:
        worst = max(e.summary.get("temp_max", lim) for e in alerts)
        return "bad", _("Temperature rose to %(t)s °C (limit %(l)s °C) in %(n)s event(s).") % {"t": f"{worst:.1f}", "l": f"{lim:.0f}", "n": len(alerts)}
    if not sensors:
        return "na", _("No sensor data.")
    return "ok", _("%(n)s sensor reports, all within the %(l)s °C limit.") % {"n": len(sensors), "l": f"{lim:.0f}"}


def integrity(ctx, p):
    from epcis.capture import content_hash
    bad = [e for e in ctx["events"] if content_hash(e.doc) != e.content_hash]
    if bad:
        return "bad", _("%(n)s events have changed after capture.") % {"n": len(bad)}
    return "ok", _("The SHA-256 content hash of all %(n)s events matches the captured content.") % {"n": len(ctx["events"])}


def certification(ctx, p):
    d, item = ctx["d"], ctx["item"]
    cert = (p.get("cert") or "").strip() or (item.attrs.get("certification") if item else "")
    if not cert:
        return None
    hs = d["harvests"]
    has = all(cert in (h["party"].certifications or []) for h in hs if h["party"])
    if has and hs:
        return "ok", _("%(c)s certificate of the producer is valid.") % {"c": cert}
    return "bad", _("The claimed %(c)s certificate was not found for every producer.") % {"c": cert}


def required_ilmd(ctx, p):
    # erätiedot (ILMD) kuuluvat EPCIS:ssä vain erän luoviin tapahtumiin: muunnos tai ObjectEvent ADD
    evs = [e for e in _step_events(ctx, p.get("step"))
           if e.event_type == "TransformationEvent" or (e.event_type == "ObjectEvent" and e.action == "ADD")]
    need = [f for f in (p.get("fields") or []) if f]
    if not evs or not need:
        return "na", _("No events in this step yet.")
    miss = sorted({f for e in evs for f in need if not (e.doc.get("ilmd") or {}).get(f) and not e.doc.get(f)})
    if miss:
        return "bad", _("Required lot data is missing: %(f)s.") % {"f": ", ".join(miss)}
    return "ok", _("All %(n)s lot-creating events of the step contain %(f)s.") % {"n": len(evs), "f": ", ".join(need)}


def step_before(ctx, p):
    """Rakenteellinen järjestys: jos myöhempi vaihe on kirjattu, aiemman pitää löytyä ketjusta."""
    first, then = p.get("step"), p.get("then")
    a, b = ctx["step_events"].get(first, []), ctx["step_events"].get(then, [])
    names = ctx["step_names"]
    state = {st["key"]: st["state"] for st in ctx["d"].get("steps", [])}
    if b and not a and state.get(first) == "skipped":   # haarautuva malli: aiempi vaihe ei ole tämän erän reitillä
        return "na", _("%(a)s is not on the route of this lot.") % {"a": names.get(first, first)}
    if b and not a:
        return "bad", _("%(b)s is recorded but %(a)s is missing from the chain.") % {"a": names.get(first, first), "b": names.get(then, then)}
    if a and b:
        return "ok", _("%(a)s is found in the chain before %(b)s.") % {"a": names.get(first, first), "b": names.get(then, then)}
    return "na", _("No events in this step yet.")


def route(ctx, p):
    """Reitti mallin mukainen: lähetyksen vastaanottaja on jonkin seuraavan vaiheen toimija ja lavan vastaanottaa
    se, jolle se lähetettiin. Päätellään tunnisteista (SSCC, GLN), ei ajasta."""
    from core.models import Party
    from chain.engine import next_parties
    d = ctx["d"]
    steps = d["model"]["steps"]
    names = dict(Party.objects.values_list("gln", "name"))
    bad, n = [], 0
    for st in d["steps"]:
        if st["key"] == "_other":
            continue
        allowed = next_parties(steps, st["key"])
        for e in st["events"]:
            if not e.dest_gln or e.dest_gln == (st.get("party") or ""):
                continue
            n += 1
            if allowed and e.dest_gln not in allowed:
                bad.append(_("%(s)s: sent to %(p)s, which is not a next step of the process.") % {"s": st["label"], "p": names.get(e.dest_gln, e.dest_gln)})
    # SSCC -> [(lähettäjä, vastaanottaja)] (sama lava voi jatkaa sellaisenaan, esim. terminaalista kauppaan)
    dest = {}
    for e in ctx["events"]:
        if e.biz_step == "shipping" and e.dest_gln:
            src = getattr(e, "source_gln", "") or (e.party.gln if e.party else "")
            for k in e.keys.all():
                if k.kind == "sscc":
                    dest.setdefault(k.key, []).append((src, e.dest_gln))
    for e in ctx["events"]:
        if e.biz_step != "receiving" or e.party is None:
            continue
        # Vastaanottoa verrataan vain sen lähettäjän lähetyksiin, joka on merkitty vastaanottoon. Jos lähettäjän
        # lähetys puuttuu, se ei ole reittipoikkeama (puuttuvan vaiheen tunnistaa "Pakollinen edeltävä vaihe").
        src = getattr(e, "source_gln", "")
        for k in e.keys.all():
            if k.kind != "sscc":
                continue
            sent = [d for s, d in dest.get(k.key, []) if not src or s == src]
            if sent and e.party.gln not in sent:
                bad.append(_("%(u)s was sent to %(a)s but received by %(b)s.") % {
                    "u": gs1.hri(k.key), "a": ", ".join(names.get(g, g) for g in dict.fromkeys(sent)), "b": e.party.name})
    if bad:
        return "bad", " ".join(dict.fromkeys(bad))
    if not n:
        return "na", _("No shipments yet.")
    return "ok", _("All %(n)s shipments went to a next step of the process and were received by the receiver.") % {"n": n}


def quantity_balance(ctx, p):
    """Määrätase saman erän bizStepien välillä, esim. hyllytetty >= myyty + hävikki."""
    from epcis.trace import _units
    from epcis.capture import item_for
    d = ctx["d"]
    lk = d["lot_key"]
    evs = _step_events(ctx, p.get("step"))
    in_step = p.get("in_biz_step") or "stocking"
    out_steps = p.get("out_biz_steps") or ["retail_selling", "destroying"]
    tin = tout = 0.0
    for e in evs:
        for k in e.keys.all():
            if k.lot_key != lk:
                continue
            u = _units(d["item"], k.qty, item_for(gs1.gtin_of(k.key)))
            if e.biz_step == in_step:
                tin += u
            elif e.biz_step in out_steps:
                tout += u
    if not tin and not tout:
        return "na", _("No events in this step yet.")
    if tout > tin + 1e-6:
        return "bad", _("%(o)s units leave the step but only %(i)s came in.") % {"o": _fmt(tout), "i": _fmt(tin)}
    return "ok", _("%(o)s of %(i)s units accounted for.") % {"o": _fmt(tout), "i": _fmt(tin)}


RULES = {r.key: r for r in [
    RuleType("origin", _l("Origin event"), _l("The lot has an origin (harvest) event with the required lot data, recorded by a registered producer."),
             "fa-seedling", origin, [Param("required_ilmd", "ilmd", _l("Required lot data (ILMD)"), ["cbvmda:harvestStartDate"],
                                           _l("Choose from the list the lot data fields the harvest event must contain.")),
                                     Param("producer_stage", "stage", _l("Party stage of the origin"), "producer",
                                           _l("The harvest must be recorded by a party of this stage. – = any party."))]),
    RuleType("parties_identified", _l("Parties identified by GLN"), _l("Every event comes from a location registered in the GLN registry."),
             "fa-location-dot", parties_identified, scope="both"),
    RuleType("mass_balance", _l("Mass balance"), _l("The weight packed may not exceed the weight of the input lots."),
             "fa-scale-balanced", mass_balance, [Param("max_ratio", "number", _l("Highest allowed output / input ratio"), 1.0,
                                                      _l("Packed weight divided by the weight of the input lots may be at most this. 1 = no more out than in, 1.05 = 5 % tolerance."), "1.0")]),
    RuleType("handover", _l("Unbroken chain"), _l("Every shipped logistic unit (SSCC) has a receiving record. An open shipment is a state, not a deviation."),
             "fa-link", handover),
    RuleType("temperature", _l("Cold chain"), _l("Sensor readings stay within the limit. Without a limit, the product temperature class is used."),
             "fa-temperature-half", temperature, [Param("steps", "steps", _l("Steps (empty = all)"), [],
                                                        _l("Tick the steps whose sensor readings are checked. Nothing ticked = every step.")),
                                                  Param("max_c", "number", _l("Upper limit °C (empty = by product)"), None,
                                                        _l("Highest allowed temperature in degrees Celsius. Empty = the limit comes from the storage class of the product (fresh or frozen)."), "6")], scope="both"),
    RuleType("integrity", _l("Event integrity"), _l("The SHA-256 content hash of every event matches the captured content."),
             "fa-fingerprint", integrity, scope="both"),
    RuleType("certification", _l("Certification"), _l("The producers hold the certificate the product claims."),
             "fa-certificate", certification, [Param("cert", "text", _l("Certificate (empty = from the product)"), "",
                                                    _l("Name of the certificate every producer must hold, as written on the party card. Empty = the certificate on the product card."), "Organic")]),
    RuleType("required_ilmd", _l("Required lot data"), _l("The events that create a lot in this step (transformation or commissioning) contain the named lot master data (ILMD) fields."),
             "fa-list-check", required_ilmd, [Param("step", "step", _l("Step"), "", _l("The step whose lot-creating events (packing or harvest) are checked.")),
                                             Param("fields", "ilmd", _l("Fields"), [], _l("Choose from the list the lot data (ILMD) fields that the events creating a lot must contain."))], scope="both"),
    RuleType("step_before", _l("Required preceding step"), _l("If the later step is recorded, the earlier step must be found in the chain. Order comes from the chain, not from time."),
             "fa-arrow-right-arrow-left", step_before, [Param("step", "step", _l("Earlier step"), "", _l("The step that must be found in the chain.")),
                                                        Param("then", "step", _l("Later step"), "", _l("When this step has been recorded, the earlier step is required."))], scope="both"),
    RuleType("route", _l("Route follows the process"), _l("Every shipment goes to the party of one of the next steps of the process, and every pallet is received by the party it was sent to. The route can branch and join; the route taken comes from the identifiers, not from time."),
             "fa-route", route, [], scope="main"),
    RuleType("quantity_balance", _l("Quantity balance"), _l("Within a step, the quantity leaving (e.g. sold and waste) may not exceed the quantity that came in."),
             "fa-equals", quantity_balance, [Param("step", "step", _l("Step"), "", _l("The step whose quantities are compared.")),
                                             Param("in_biz_step", "bizstep", _l("Incoming business step"), "stocking", _l("Events with this business step bring quantity into the step, e.g. receiving into stock.")),
                                             Param("out_biz_steps", "bizsteps", _l("Outgoing business steps"), ["retail_selling", "destroying"], _l("Events with these business steps take quantity out of the step, e.g. sold and destroyed."))], scope="both"),
]}


def evaluate(rule: dict, ctx: dict) -> dict | None:
    rt = RULES.get(rule.get("rule_type"))
    if not rt:
        return None
    params = {pp.name: pp.default for pp in rt.params}
    kinds = {pp.name: pp.kind for pp in rt.params}
    # tyhjä arvo = oletus; erätietokenttien tyhjä lista on käyttäjän valinta "ei vaadittuja kenttiä"
    given = rule.get("params") if isinstance(rule.get("params"), dict) else {}
    params.update({k: v for k, v in given.items() if v not in (None, "", []) or (v == [] and kinds.get(k) == "ilmd")})
    severity = rule.get("severity") if rule.get("severity") in ("warn", "fail") else "warn"   # ok/tuntematon ei peitä virhettä
    try:
        res = rt.fn(ctx, params)
    except Exception:  # noqa: BLE001 – virheellinen sääntöparametri ei saa kaataa sivua eikä näyttää tarkistusta onnistuneena
        logging.getLogger(__name__).exception("rule %s failed", rt.key)
        res = ("minor", _("The check could not be evaluated."))
    if res is None:
        return None
    outcome, detail = res
    status = {"ok": "ok", "na": "na", "minor": "warn", "bad": severity}[outcome]
    return {"key": rule.get("key") or rt.key, "rule_type": rt.key, "label": str(rt.label), "status": status, "detail": detail,
            "icon": rt.icon, "public": rule.get("public", True)}


def catalog(scope: str = "main") -> list[dict]:
    """Rakentajan sääntöpaletti."""
    return [{"type": r.key, "label": str(r.label), "help": str(r.help), "icon": r.icon, "scope": r.scope,
             "params": [{"name": p.name, "kind": p.kind, "label": str(p.label), "default": p.default, "hint": str(p.hint),
                         "example": p.example} for p in r.params]}
            for r in RULES.values() if scope == "main" or r.scope == "both"]

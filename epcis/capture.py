# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS-sanomien vastaanotto: jäsennys, validointi, normalisointi ja tallennus.

Sisään kelpaa
  * EPCIS 2.0 JSON-LD: EPCISDocument, yksittäinen tapahtuma tai tapahtumalista
  * EPCIS 2.0 XML (urn:epcglobal:epcis:xsd:2) ja EPCIS 1.2 XML (xsd:1)
Tunnisteet voivat olla EPC URN- tai GS1 Digital Link -muodossa; tallennus on Digital Link -muodossa.
Tapahtumalle, jolla ei ole eventID:tä, muodostetaan sisällöstä SHA-256-tiiviste (ni:///sha-256;...).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone as dtz

from django.db import transaction
from django.utils import timezone

from core import cbv, gs1
from core.models import Location, Party, TradeItem

from .models import CaptureJob, Event, EventKey

CONTEXT = ["https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld",
           {"bg": "https://bluugo.fi/epcis/voc/"}]

FRESH_LIMIT = 8.0     # °C, tuoreet marjat
FROZEN_LIMIT = -15.0  # °C, pakasteet


class CaptureError(Exception):
    pass


# ---------------------------------------------------------------- apurit
def parse_time(value: str) -> datetime:
    if not value:
        raise ValueError("missing time")
    v = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(v)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dtz.utc)
    return dt


def canonical(ev: dict) -> str:
    body = {k: v for k, v in ev.items() if k not in ("eventID", "recordTime", "@context", "errorDeclaration")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(ev: dict) -> str:
    return hashlib.sha256(canonical(ev).encode("utf-8")).hexdigest()


def hash_event_id(ev: dict) -> str:
    return f"ni:///sha-256;{content_hash(ev)}?ver=CBV2.0"


_item_cache: dict[str, TradeItem | None] = {}


def item_for(gtin: str | None) -> TradeItem | None:
    if not gtin:
        return None
    g = gs1.gtin14(gtin)
    if g not in _item_cache:
        _item_cache[g] = TradeItem.objects.filter(gtin=g).select_related("contains").first()
    return _item_cache[g]


def clear_cache():
    _item_cache.clear()
    _loc_cache.clear()


def lot_key_for(uri: str) -> str:
    """Erän avain: kuluttajatason GTIN + erä. Laatikko (ltk) ja sen rasiat jakavat saman avaimen,
    koska pakkaamo merkitsee molemmat samalla eränumerolla (GS1-tuotehierarkia)."""
    g, lot = gs1.gtin_of(uri), gs1.lot_of(uri)
    if not g or not lot:
        return ""
    it = item_for(g)
    fam = it.consumer_item.gtin if it else gs1.gtin14(g)
    return f"{fam}|{lot}"


_loc_cache: dict[str, Party | None] = {}


def party_for_location(uri: str) -> Party | None:
    g = gs1.gln_of(uri or "")
    if not g:
        return None
    if g not in _loc_cache:
        loc = Location.objects.filter(gln=g).select_related("party").first()
        _loc_cache[g] = loc.party if loc else Party.objects.filter(gln=g).first()
    return _loc_cache[g]


# ---------------------------------------------------------------- normalisointi
def _norm_list(lst):
    return [gs1.normalize(x) for x in lst or []]


def _norm_qty(lst):
    out = []
    for q in lst or []:
        q = dict(q)
        q["epcClass"] = gs1.normalize(q.get("epcClass", ""))
        if "quantity" in q:
            try:
                q["quantity"] = float(q["quantity"])
                if q["quantity"].is_integer():
                    q["quantity"] = int(q["quantity"])
            except (TypeError, ValueError):
                pass
        out.append(q)
    return out


def _norm_id(obj):
    if isinstance(obj, dict) and "id" in obj:
        return {"id": gs1.normalize(obj["id"])}
    if isinstance(obj, str):
        return {"id": gs1.normalize(obj)}
    return obj


def normalize_event(ev: dict) -> dict:
    ev = copy.deepcopy(ev)
    ev.pop("@context", None)
    t = ev.get("type") or ev.get("isA") or ev.get("eventType")
    if t:
        ev["type"] = t
    ev.pop("isA", None)
    for k in ("epcList", "childEPCs", "inputEPCList", "outputEPCList"):
        if k in ev:
            ev[k] = _norm_list(ev[k])
            if not ev[k]:
                ev.pop(k)   # tyhjä lista (XML:n <epcList/>) ei muuta tapahtuman sisältöä
    for k in ("quantityList", "childQuantityList", "inputQuantityList", "outputQuantityList"):
        if k in ev:
            ev[k] = _norm_qty(ev[k])
    if ev.get("parentID"):
        ev["parentID"] = gs1.normalize(ev["parentID"])
    for k in ("readPoint", "bizLocation"):
        if k in ev:
            ev[k] = _norm_id(ev[k])
    if "bizStep" in ev:
        ev["bizStep"] = cbv.short(ev["bizStep"])
    if "disposition" in ev:
        ev["disposition"] = cbv.short(ev["disposition"])
    for k, tkey, vkey in (("sourceList", "type", "source"), ("destinationList", "type", "destination")):
        if k in ev:
            ev[k] = [{"type": cbv.short(s.get("type")), vkey: gs1.normalize(s.get(vkey, ""))} for s in ev[k]]
    if "bizTransactionList" in ev:
        ev["bizTransactionList"] = [{"type": cbv.short(b.get("type", "")), "bizTransaction": b.get("bizTransaction", "")}
                                    for b in ev["bizTransactionList"]]
    return ev


# ---------------------------------------------------------------- validointi
_XML_NAME = re.compile(r"^[A-Za-z_][\w.-]*(:[A-Za-z_][\w.-]*)?$")


def bad_names(obj, path="", depth=0) -> list[str]:
    """Kaikkien kenttien nimien on oltava XML-nimiä (QName): laajennuskentät, ILMD ja sensoriattribuutit
    kirjoitetaan XML-vientiin elementin ja attribuutin niminä. Myös sisäkkäisyys rajataan."""
    bad = []
    if depth > 12:
        return [f"{path or 'event'}: nesting too deep"]
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.startswith("@"):
                continue
            if not isinstance(k, str) or not _XML_NAME.match(k):
                bad.append(f"invalid field name: {path}{k!r}")
            else:
                bad += bad_names(v, f"{path}{k}.", depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            bad += bad_names(v, path, depth + 1)
    return bad


def validate_event(ev: dict) -> tuple[list[str], list[str]]:
    err, warn = [], []
    t = ev.get("type")
    if t not in cbv.EVENT_TYPES:
        err.append(f"unknown event type: {t}")
        return err, warn
    err += bad_names(ev)[:5]
    if "ilmd" in ev and not isinstance(ev["ilmd"], dict):
        err.append("ilmd must be an object")
    try:
        parse_time(ev.get("eventTime", ""))
    except ValueError:
        err.append("eventTime missing or not ISO 8601")
    if not ev.get("eventTimeZoneOffset"):
        warn.append("eventTimeZoneOffset missing – taken from eventTime")
    if t in ("ObjectEvent", "AggregationEvent", "TransactionEvent", "AssociationEvent") and ev.get("action") not in cbv.ACTIONS:
        err.append("action must be ADD, OBSERVE or DELETE")
    if t == "ObjectEvent" and not (ev.get("epcList") or ev.get("quantityList")):
        err.append("ObjectEvent needs epcList or quantityList")
    if t == "AggregationEvent" and ev.get("action") in ("ADD", "OBSERVE") and not ev.get("parentID"):
        err.append("AggregationEvent ADD/OBSERVE needs parentID")
    if t == "TransformationEvent" and not ((ev.get("inputEPCList") or ev.get("inputQuantityList")) and
                                          (ev.get("outputEPCList") or ev.get("outputQuantityList"))):
        err.append("TransformationEvent needs inputs and outputs")
    ids = []
    for k in ("epcList", "childEPCs", "inputEPCList", "outputEPCList"):
        ids += ev.get(k, [])
    for k in ("quantityList", "childQuantityList", "inputQuantityList", "outputQuantityList"):
        ids += [q.get("epcClass", "") for q in ev.get(k, [])]
        for q in ev.get(k, []):
            if "quantity" in q and not isinstance(q["quantity"], (int, float)):
                err.append(f"quantity is not a number: {q['quantity']}")
    if ev.get("parentID"):
        ids.append(ev["parentID"])
    for k in ("readPoint", "bizLocation"):
        if ev.get(k, {}).get("id"):
            ids.append(ev[k]["id"])
    for i in ids:
        e = gs1.validate_uri(i)
        if e:
            err.append(e)
    if ev.get("bizStep") and not cbv.is_standard(cbv.BIZ_STEPS, ev["bizStep"]) and ":" not in ev["bizStep"]:
        warn.append(f"bizStep '{ev['bizStep']}' is not in CBV 2.0")
    for k in ("readPoint", "bizLocation"):
        rid = ev.get(k, {}).get("id")
        if rid and gs1.gln_of(rid):
            p = party_for_location(rid)
            if not p:
                warn.append(f"{k} GLN {gs1.gln_of(rid)} is not in the party registry")
            elif not p.active:
                warn.append(f"{k} GLN {gs1.gln_of(rid)} belongs to an inactive party ({p.name})")
    # ei aktiivinen tuote: sanoma otetaan vastaan (historia ei saa kadota), mutta siitä huomautetaan
    for g in sorted({gs1.gtin_of(i) for i in ids if gs1.gtin_of(i)}):
        it = item_for(g)
        if it and not it.active:
            warn.append(f"GTIN {it.gtin} ({it.label}) is an inactive product")
    return err, warn


# ---------------------------------------------------------------- indeksi ja yhteenveto
def _keys(ev: dict):
    out = []

    def add(uri, role, qty=None, uom=""):
        if not uri:
            return
        out.append(EventKey(key=uri, role=role, kind=gs1.kind_of(uri)[:8], lot_key=lot_key_for(uri), qty=qty, uom=uom or ""))

    for u in ev.get("epcList", []):
        add(u, "epc")
    for u in ev.get("childEPCs", []):
        add(u, "child")
    for u in ev.get("inputEPCList", []):
        add(u, "input")
    for u in ev.get("outputEPCList", []):
        add(u, "output")
    if ev.get("parentID"):
        add(ev["parentID"], "parent")
    for k, role in (("quantityList", "quantity"), ("childQuantityList", "child"),
                    ("inputQuantityList", "input"), ("outputQuantityList", "output")):
        for q in ev.get(k, []):
            add(q.get("epcClass"), role, q.get("quantity"), q.get("uom", ""))
    return out


def _sensor(ev: dict):
    vals = []
    for se in ev.get("sensorElementList", []):
        for r in se.get("sensorReport", []):
            if "Temperature" in str(r.get("type", "")):
                for f in ("value", "minValue", "maxValue", "meanValue"):
                    if isinstance(r.get(f), (int, float)):
                        vals.append((f, float(r[f])))
    return vals


def _temp_limit(keys) -> float | None:
    """Hälytysraja tuotteiden säilytyslämpötilasta. None = kaikkien tunnettujen tuotteiden säilytys "ei tiedossa"."""
    classes = set()
    for k in keys:
        if k.kind in ("lgtin", "sgtin", "gtin"):
            it = item_for(gs1.gtin_of(k.key))
            classes.add(it.temp_class if it else "")
        elif k.kind == "sscc":
            agg = EventKey.objects.filter(key=k.key, role="parent", event__action="ADD").select_related("event").first()
            if agg:
                for q in agg.event.doc.get("childQuantityList", []):
                    it = item_for(gs1.gtin_of(q.get("epcClass", "")))
                    classes.add(it.temp_class if it else "")
    if "frozen" in classes:
        return FROZEN_LIMIT
    if classes and classes <= {"unknown"}:
        return None
    return FRESH_LIMIT


# ---------------------------------------------------------------- tallennus
def store_event(ev: dict, job: CaptureJob | None, via: str, party: Party | None = None,
                allowed: set | None = None) -> tuple[Event | None, list, list]:
    ev = normalize_event(ev)
    err, warn = validate_event(ev)
    if err:
        return None, err, warn
    if not ev.get("eventID"):
        ev["eventID"] = hash_event_id(ev)
    if Event.objects.filter(event_id=ev["eventID"]).exists():
        return None, [], [f"duplicate eventID skipped: {ev['eventID'][:60]}"]
    et = parse_time(ev["eventTime"])
    off = ev.get("eventTimeZoneOffset") or et.strftime("%z")
    if off and len(off) == 5:
        off = off[:3] + ":" + off[3:]
    ev["eventTimeZoneOffset"] = off or "+00:00"
    now = timezone.now()
    ev.setdefault("recordTime", now.isoformat(timespec="milliseconds"))
    p = party_for_location(ev.get("bizLocation", {}).get("id")) or party_for_location(ev.get("readPoint", {}).get("id")) or party
    if allowed is not None and (p is None or p.id not in allowed):
        # käyttäjä kirjaa vain omia vaiheitaan: tapahtuman sijainnin pitää kuulua jollekin hänen toimijoistaan
        return None, [f"the location of the event does not belong to your parties ({p.name if p else 'unknown GLN'})"], warn
    src = next((gs1.gln_of(s["source"]) for s in ev.get("sourceList", []) if s.get("type") == "owning_party"), "") or ""
    dst = next((gs1.gln_of(s["destination"]) for s in ev.get("destinationList", []) if s.get("type") == "owning_party"), "") or ""
    keys = _keys(ev)
    from .stock import recall_of, recalled_in
    is_recall = ev.get("disposition") == "recalled"   # takaisinvetosanoma itse: luo takaisinvedon, ei estetä
    rec = [] if is_recall else recalled_in(keys)
    if rec:   # takaisinvedettyä erää (tai sitä sisältävää lavaa) ei voi enää kirjata missään prosessin vaiheessa
        r = recall_of(rec[0])
        return None, [f"lot {rec[0].split('|')[-1]} has been recalled: {r.reason if r else ''}"], warn
    sensor = _sensor(ev)
    alert = False
    if sensor:
        lim = _temp_limit(keys)
        alert = lim is not None and any(v > lim for f, v in sensor if f in ("value", "maxValue"))
    summ = {
        "n_epc": len(ev.get("epcList", [])) + len(ev.get("childEPCs", [])),
        "qty": [{"c": q.get("epcClass"), "q": q.get("quantity"), "u": q.get("uom", "")}
                for k in ("quantityList", "childQuantityList", "outputQuantityList") for q in ev.get(k, [])][:12],
        "inputs": [{"c": q.get("epcClass"), "q": q.get("quantity"), "u": q.get("uom", "")} for q in ev.get("inputQuantityList", [])][:12],
    }
    if sensor:
        summ["temp_max"] = max(v for f, v in sensor if f in ("value", "maxValue", "meanValue"))
        summ["temp_min"] = min(v for f, v in sensor if f in ("value", "minValue", "meanValue"))
    obj = Event.objects.create(
        event_id=ev["eventID"], event_type=ev["type"], action=ev.get("action", ""),
        event_time=et, tz_offset=ev["eventTimeZoneOffset"], record_time=parse_time(ev["recordTime"]),
        biz_step=ev.get("bizStep", ""), disposition=ev.get("disposition", ""),
        read_point=ev.get("readPoint", {}).get("id", ""), biz_location=ev.get("bizLocation", {}).get("id", ""),
        party=p, stage=p.stage if p else "", source_gln=src, dest_gln=dst, doc=ev,
        content_hash=content_hash(ev), capture=job, via=via, has_sensor=bool(sensor), temp_alert=alert, summary=summ,
    )
    for k in keys:
        k.event = obj
    EventKey.objects.bulk_create(keys)
    if is_recall:
        _recall_lots(ev, keys, job)
    return obj, [], warn


def _recall_lots(ev: dict, keys, job):
    """Takaisinvetosanoma (disposition recalled) vetää sanoman erät takaisin: syy bg:recallReason-kentästä.
    Sama sääntö omalle näytölle, rajapinnalle ja toisesta instanssista tulevalle sanomalle."""
    from .models import LotRecall
    reason = str(ev.get("bg:recallReason") or ev.get("bg:note") or "").strip()[:1000] or "-"
    for lk in sorted({k.lot_key for k in keys if k.lot_key}):
        gtin, _sep, lot = lk.partition("|")
        LotRecall.objects.update_or_create(lot_key=lk, defaults={"gtin": gtin, "lot": lot, "reason": reason,
                                                                 "user": job.user if job else None})


def extract_events(payload) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        raise CaptureError("payload is not a JSON object")
    t = payload.get("type") or payload.get("isA")
    if t == "EPCISDocument":
        return payload.get("epcisBody", {}).get("eventList", [])
    if t == "EPCISQueryDocument":
        return payload.get("epcisBody", {}).get("queryResults", {}).get("resultsBody", {}).get("eventList", [])
    if t in cbv.EVENT_TYPES:
        return [payload]
    if "eventList" in payload:
        return payload["eventList"]
    raise CaptureError("not an EPCISDocument or EPCIS event")


MAX_EVENTS = 5000   # yksi pyyntö: rajaa yksittäisen kirjauksen kuorma (suuremmat erät useassa pyynnössä)


def capture(raw: bytes | str | dict | list, *, via="api", party=None, user=None, content_type="") -> CaptureJob:
    """Pääsisäänkäynti. Palauttaa CaptureJobin, jossa on tallennettujen määrä ja virheet.
    Kirjautunut käyttäjä (ei pääkäyttäjä) voi kirjata vain omien toimijoidensa sijainneista."""
    from core.access import parties_of
    allowed = {p.id for p in parties_of(user)} if user is not None and not user.is_superuser else None
    if user is None and party is not None and via == "api":   # API-avain kirjaa vain oman toimijansa sijainneista
        allowed = {party.id}
    from .xmlio import parse_xml
    fmt = "json"
    if isinstance(raw, (dict, list)):
        events = extract_events(raw)
    else:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        s = text.lstrip()
        if s.startswith("<"):
            events, fmt = parse_xml(text)
        else:
            try:
                events = extract_events(json.loads(text))
            except json.JSONDecodeError as e:
                raise CaptureError(f"invalid JSON: {e}")
    if len(events) > MAX_EVENTS:
        raise CaptureError(f"too many events in one request (max {MAX_EVENTS})")
    job = CaptureJob.objects.create(party=party, user=user, via=via, fmt=fmt)
    errors, warnings, n_ok, n_bad = [], [], 0, 0
    with transaction.atomic():
        for i, ev in enumerate(events):
            obj, err, warn = store_event(ev, job, via, party, allowed)
            if err:
                n_bad += 1
                errors.append({"index": i, "type": ev.get("type") or ev.get("isA"), "errors": err})
            elif obj:
                n_ok += 1
            for w in warn:
                warnings.append({"index": i, "warning": w})
    job.n_events, job.n_failed = n_ok, n_bad
    job.errors, job.warnings = errors[:200], warnings[:200]
    job.status = "failed" if n_ok == 0 and n_bad else ("partial" if n_bad else "done")
    job.save()
    if n_ok and via != "peer":   # toisen järjestelmän lähetys: peers.receive kutsuu notifyn kaikumerkintöjen jälkeen
        from .subscriptions import notify
        notify(job)
    return job


def document(events: list[dict], sender_gln: str | None = None) -> dict:
    """EPCIS 2.0 EPCISDocument JSON-LD."""
    doc = {
        "@context": CONTEXT,
        "type": "EPCISDocument",
        "schemaVersion": "2.0",
        "creationDate": timezone.now().isoformat(timespec="milliseconds"),
        "epcisBody": {"eventList": events},
    }
    if sender_gln:
        doc["epcisHeader"] = {"sbdh:StandardBusinessDocumentHeader": {"sbdh:Sender": {"sbdh:Identifier": sender_gln}}}
    return doc

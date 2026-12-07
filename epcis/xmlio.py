# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS XML <-> JSON-LD.

Luku: EPCIS 2.0 (urn:epcglobal:epcis:xsd:2) ja EPCIS 1.2 (urn:epcglobal:epcis:xsd:1),
myös 1.2:n extension-kääreet. Kirjoitus: EPCIS 2.0 XML, tunnisteet EPC URN -muodossa,
koska XML-järjestelmät odottavat niitä useimmiten.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from core import gs1

EPCIS2 = "urn:epcglobal:epcis:xsd:2"
EPCIS1 = "urn:epcglobal:epcis:xsd:1"
NS_PREFIX = {
    "https://bluugo.fi/epcis/voc/": "bg",
    "urn:epcglobal:cbv:mda": "cbvmda",
    "https://ref.gs1.org/cbv/": "cbv",
    "https://gs1.org/voc/": "gs1",
}
EVENT_TAGS = ("ObjectEvent", "AggregationEvent", "TransformationEvent", "TransactionEvent", "AssociationEvent")


def _local(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        ns, loc = tag[1:].split("}", 1)
        return ns, loc
    return "", tag


def _prefixed(tag: str) -> str:
    ns, loc = _local(tag)
    if not ns:
        return loc
    return f"{NS_PREFIX.get(ns, 'ext')}:{loc}"


LIST_KEYS = {"bg:originLots"}


def _num(v: str):
    if not v or len(v) > 9 or (v[0] == "0" and len(v) > 1 and v[1] != "."):
        return v   # GLN, GTIN ja muut koodit pysyvät merkkijonoina
    try:
        f = float(v)
        return f if ("." in v or "e" in v.lower()) else int(f)
    except (TypeError, ValueError):
        return v


def _qty_list(el):
    out = []
    for q in el:
        if _local(q.tag)[1] != "quantityElement":
            continue
        d = {}
        for c in q:
            n = _local(c.tag)[1]
            if n == "epcClass":
                d["epcClass"] = (c.text or "").strip()
            elif n == "quantity":
                d["quantity"] = _num((c.text or "").strip())
            elif n == "uom":
                d["uom"] = (c.text or "").strip()
        out.append(d)
    return out


def _generic(el):
    """Tuntematon (laajennus)elementti: teksti tai sisäkkäinen sanakirja."""
    kids = list(el)
    if not kids:
        return _num((el.text or "").strip())
    d = {}
    for c in kids:
        k = _prefixed(c.tag)
        v = _generic(c)
        if k in d:
            d[k] = d[k] if isinstance(d[k], list) else [d[k]]
            d[k].append(v)
        else:
            d[k] = v
    tag = _prefixed(el.tag)
    if tag.endswith("List"):   # CBV: <cbvmda:farmList><cbvmda:farm>…</cbvmda:farm></cbvmda:farmList>
        inner = d.get(tag[:-4])
        return inner if isinstance(inner, list) else ([inner] if inner is not None else [])
    return d


def _sensor(el):
    out = []
    for se in el:
        item = {}
        for c in se:
            n = _local(c.tag)[1]
            if n == "sensorMetadata":
                item["sensorMetadata"] = {k: _num(v) for k, v in c.attrib.items()}
            elif n == "sensorReport":
                item.setdefault("sensorReport", []).append({k: _num(v) for k, v in c.attrib.items()})
        out.append(item)
    return out


def _event(el) -> dict:
    ev = {"type": _local(el.tag)[1]}

    def walk(parent):
        for c in parent:
            ns, n = _local(c.tag)
            if n == "extension" and ns in ("", EPCIS1, EPCIS2):
                walk(c)
                continue
            if n in ("eventTime", "recordTime", "eventTimeZoneOffset", "action", "bizStep", "disposition",
                     "parentID", "eventID", "transformationID"):
                ev[n] = (c.text or "").strip()
            elif n == "baseExtension":
                walk(c)
            elif n in ("epcList", "childEPCs", "inputEPCList", "outputEPCList"):
                ev[n] = [(e.text or "").strip() for e in c]
            elif n in ("quantityList", "childQuantityList", "inputQuantityList", "outputQuantityList"):
                ev[n] = _qty_list(c)
            elif n in ("readPoint", "bizLocation"):
                idel = next((x for x in c if _local(x.tag)[1] == "id"), None)
                if idel is not None:
                    ev[n] = {"id": (idel.text or "").strip()}
            elif n == "bizTransactionList":
                ev[n] = [{"type": b.get("type", ""), "bizTransaction": (b.text or "").strip()} for b in c]
            elif n == "sourceList":
                ev[n] = [{"type": s.get("type", ""), "source": (s.text or "").strip()} for s in c]
            elif n == "destinationList":
                ev[n] = [{"type": s.get("type", ""), "destination": (s.text or "").strip()} for s in c]
            elif n == "ilmd":
                il = {}
                for x in c:
                    k, v = _prefixed(x.tag), _generic(x)
                    if k in il:
                        il[k] = il[k] if isinstance(il[k], list) else [il[k]]
                        il[k].append(v)
                    else:
                        il[k] = [v] if k in LIST_KEYS else v
                ev["ilmd"] = il
            elif n == "sensorElementList":
                ev["sensorElementList"] = _sensor(c)
            elif ns and ns not in (EPCIS1, EPCIS2):
                ev[_prefixed(c.tag)] = _generic(c)
    walk(el)
    return ev


def parse_xml(text: str) -> tuple[list[dict], str]:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:   # EPCIS ei käytä DTD:tä; estää entiteettipommit
        from .capture import CaptureError
        raise CaptureError("invalid XML: DOCTYPE and ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        from .capture import CaptureError
        raise CaptureError(f"invalid XML: {e}")
    ns = _local(root.tag)[0]
    fmt = "xml12" if ns == EPCIS1 else "xml"
    events = []
    for el in root.iter():
        n = _local(el.tag)[1]
        if n in EVENT_TAGS:
            events.append(_event(el))
    return events, fmt


# ---------------------------------------------------------------- kirjoitus
def _x(tag, text):
    return f"<{tag}>{escape(str(text))}</{tag}>"


def _ids(tag, lst):
    return f"<{tag}>" + "".join(_x("epc", gs1.dl_to_urn(u)) for u in lst) + f"</{tag}>"


def _qty(tag, lst):
    s = f"<{tag}>"
    for q in lst:
        s += "<quantityElement>" + _x("epcClass", gs1.dl_to_urn(q.get("epcClass", "")))
        if "quantity" in q:
            s += _x("quantity", q["quantity"])
        if q.get("uom"):
            s += _x("uom", q["uom"])
        s += "</quantityElement>"
    return s + f"</{tag}>"


def _ext_el(key, val):
    tag = key if ":" in key else f"bg:{key}"
    if isinstance(val, dict):
        return f"<{tag}>" + "".join(_ext_el(k, v) for k, v in val.items()) + f"</{tag}>"
    if isinstance(val, list):
        if tag.endswith("List"):
            return f"<{tag}>" + "".join(_ext_el(tag[:-4], v) for v in val) + f"</{tag}>"
        return "".join(_ext_el(key, v) for v in val)
    return _x(tag, val)


ORDER = {
    "ObjectEvent": ["epcList", "action", "bizStep", "disposition", "readPoint", "bizLocation", "bizTransactionList",
                    "quantityList", "sourceList", "destinationList", "sensorElementList", "ilmd"],
    "AggregationEvent": ["parentID", "childEPCs", "action", "bizStep", "disposition", "readPoint", "bizLocation",
                         "bizTransactionList", "childQuantityList", "sourceList", "destinationList", "sensorElementList"],
    "TransformationEvent": ["inputEPCList", "inputQuantityList", "outputEPCList", "outputQuantityList", "transformationID",
                            "bizStep", "disposition", "readPoint", "bizLocation", "bizTransactionList", "sourceList",
                            "destinationList", "sensorElementList", "ilmd"],
}
STD = {"type", "eventTime", "eventTimeZoneOffset", "recordTime", "eventID", "@context", "certificationInfo"}


def event_xml(ev: dict) -> str:
    t = ev.get("type", "ObjectEvent")
    s = f"<{t}>" + _x("eventTime", ev.get("eventTime", ""))
    if ev.get("recordTime"):
        s += _x("recordTime", ev["recordTime"])
    s += _x("eventTimeZoneOffset", ev.get("eventTimeZoneOffset", "+00:00"))
    if ev.get("eventID"):
        s += _x("eventID", ev["eventID"])
    used = set(STD)
    for k in ORDER.get(t, ORDER["ObjectEvent"]):
        if k == "epcList" and t == "ObjectEvent" and k not in ev:
            s += "<epcList/>"
            continue
        if k not in ev:
            continue
        used.add(k)
        v = ev[k]
        if k in ("epcList", "childEPCs", "inputEPCList", "outputEPCList"):
            s += _ids(k, v)
        elif k.endswith("uantityList"):
            s += _qty(k, v)
        elif k in ("readPoint", "bizLocation"):
            s += f"<{k}>" + _x("id", gs1.dl_to_urn(v.get("id", ""))) + f"</{k}>"
        elif k == "parentID":
            s += _x(k, gs1.dl_to_urn(v))
        elif k == "action":
            s += _x(k, v)
        elif k in ("bizStep", "disposition"):
            pref = "bizstep" if k == "bizStep" else "disp"
            s += _x(k, v if ":" in v else f"urn:epcglobal:cbv:{pref}:{v}")
        elif k == "bizTransactionList":
            s += "<bizTransactionList>" + "".join(
                f'<bizTransaction type="urn:epcglobal:cbv:btt:{escape(b.get("type", ""))}">{escape(b.get("bizTransaction", ""))}</bizTransaction>'
                for b in v) + "</bizTransactionList>"
        elif k in ("sourceList", "destinationList"):
            one = "source" if k == "sourceList" else "destination"
            s += f"<{k}>" + "".join(
                f'<{one} type="urn:epcglobal:cbv:sdt:{escape(x.get("type", ""))}">{escape(gs1.dl_to_urn(x.get(one, "")))}</{one}>'
                for x in v) + f"</{k}>"
        elif k == "sensorElementList":
            s += "<sensorElementList>"
            for se in v:
                s += "<sensorElement>"
                md = se.get("sensorMetadata")
                if md:
                    s += "<sensorMetadata " + " ".join(f'{a}="{escape(str(b))}"' for a, b in md.items()) + "/>"
                for r in se.get("sensorReport", []):
                    s += "<sensorReport " + " ".join(f'{a}="{escape(str(b))}"' for a, b in r.items()) + "/>"
                s += "</sensorElement>"
            s += "</sensorElementList>"
        elif k == "ilmd":
            s += "<ilmd>" + "".join(_ext_el(a, b) for a, b in v.items()) + "</ilmd>"
        elif k == "transformationID":
            s += _x(k, v)
    for k, v in ev.items():
        if k not in used and ":" in k:
            s += _ext_el(k, v)
    return s + f"</{t}>"


def document_xml(events: list[dict], query: bool = False) -> str:
    from django.utils import timezone
    head = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<epcis:{"EPCISQueryDocument" if query else "EPCISDocument"} xmlns:epcis="{EPCIS2}" '
            'xmlns:bg="https://bluugo.fi/epcis/voc/" xmlns:cbvmda="urn:epcglobal:cbv:mda" '
            'xmlns:gs1="https://gs1.org/voc/" '
            f'schemaVersion="2.0" creationDate="{timezone.now().isoformat(timespec="seconds")}">\n')
    body = "".join("    " + event_xml(e) + "\n" for e in events)
    if query:
        return (head + "  <EPCISBody><epcisq:QueryResults xmlns:epcisq=\"urn:epcglobal:epcis-query:xsd:2\">"
                "<queryName>SimpleEventQuery</queryName><resultsBody><EventList>\n" + body +
                "  </EventList></resultsBody></epcisq:QueryResults></EPCISBody>\n</epcis:EPCISQueryDocument>\n")
    return head + "  <EPCISBody><EventList>\n" + body + "  </EventList></EPCISBody>\n</epcis:EPCISDocument>\n"

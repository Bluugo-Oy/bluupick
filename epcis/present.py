# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS-tapahtuma ihmiselle luettavaksi: otsikko, objektit pakkaustasoineen, paikka ja toimija."""
from __future__ import annotations

from django.utils.translation import gettext as _

from core import cbv, gs1
from core.models import Location, Party

from .capture import item_for

_loc: dict[str, Location | None] = {}
_party: dict[str, Party | None] = {}


def _reset(**kw):
    """Välimuisti elää yhden pyynnön: sijainnin tai toimijan muutos (nimi, karttapiste) näkyy heti jokaisessa työprosessissa."""
    _loc.clear()
    _party.clear()


from django.core.signals import request_started  # noqa: E402

request_started.connect(_reset, dispatch_uid="epcis.present.reset")


def location(uri: str):
    if not uri:
        return None
    if uri not in _loc:
        _loc[uri] = Location.by_uri(uri)
    return _loc[uri]


def party(uri: str):
    g = gs1.gln_of(uri or "")
    if not g:
        return None
    if g not in _party:
        _party[g] = Party.objects.filter(gln=g).first() or (location(uri).party if location(uri) else None)
    return _party[g]


def qty_text(cls: str, q, uom: str = "") -> dict:
    it = item_for(gs1.gtin_of(cls))
    lot = gs1.lot_of(cls)
    unit = cbv.UOM.get(uom, "") if uom else (_("cases") if it and it.level == "case" else _("pcs"))
    level = it.level if it else "other"
    icon = {"bulk": "fa-basket-shopping", "consumer": "fa-box-open", "case": "fa-box"}.get(level, "fa-cube")
    return {"qty": q, "unit": str(unit), "name": it.label if it else gs1.hri(cls), "lot": lot, "icon": icon,
            "level": level, "uri": cls, "item": it}


def objects(doc: dict) -> list[dict]:
    """Kaikki tapahtuman objektit rooleineen näyttöä varten."""
    out = []
    if doc.get("parentID"):
        out.append({"role": "parent", "uri": doc["parentID"], "icon": "fa-pallet", "name": gs1.hri(doc["parentID"]), "kind": "sscc"})
    for k, role in (("epcList", "epc"), ("childEPCs", "child"), ("inputEPCList", "input"), ("outputEPCList", "output")):
        for u in doc.get(k, []):
            kind = gs1.kind_of(u)
            out.append({"role": role, "uri": u, "icon": "fa-pallet" if kind == "sscc" else "fa-tag", "name": gs1.hri(u), "kind": kind})
    for k, role in (("quantityList", "quantity"), ("childQuantityList", "child"), ("inputQuantityList", "input"),
                    ("outputQuantityList", "output")):
        for q in doc.get(k, []):
            d = qty_text(q.get("epcClass", ""), q.get("quantity"), q.get("uom", ""))
            d.update(role=role, kind="lgtin")
            out.append(d)
    return out


def describe(e) -> dict:
    doc = e.doc
    objs = objects(doc)
    lo = location(e.biz_location) or location(e.read_point)
    rp = location(e.read_point)
    ssccs = [o for o in objs if o.get("kind") == "sscc"]
    qtys = [o for o in objs if o.get("kind") == "lgtin"]
    parts = []
    if e.event_type == "TransformationEvent":
        ins = [o for o in qtys if o["role"] == "input"]
        outs = [o for o in qtys if o["role"] == "output"]
        if ins and outs:
            kg = sum(float(o["qty"] or 0) for o in ins)
            parts.append(f"{kg:,.0f} kg → {sum(float(o['qty'] or 0) for o in outs):,.0f} {outs[0]['unit']} · {outs[0]['name']}".replace(",", " "))
    else:
        if e.event_type == "AggregationEvent" and doc.get("parentID"):
            parts.append(f"{_('pallet') if e.stage != 'wholesale' or 'roll' not in str(doc.get('bg:carrierType', '')) else _('roll cage')} {gs1.hri(doc['parentID'])}")
        elif ssccs:
            parts.append(f"{len(ssccs)} × SSCC" if len(ssccs) > 1 else gs1.hri(ssccs[0]["uri"]))
        for o in qtys[:2]:   # määrätön rivi (esim. takaisinveto koskee koko erää): vain tuote
            parts.append(f"{float(o['qty']):,.0f} {o['unit']} {o['name']}".replace(",", " ") if o.get("qty") not in (None, "") else str(o["name"]))
        if len(qtys) > 2:
            parts.append(f"+{len(qtys) - 2}")
    lots = sorted({o["lot"] for o in qtys if o.get("lot")})
    temp = e.summary.get("temp_max") if e.has_sensor else None
    recall = e.disposition == "recalled"   # takaisinvetosanoma (bizStep holding) näytetään takaisinvetona
    return {"title": _("Recall") if recall else cbv.label(cbv.BIZ_STEPS, e.biz_step) or e.event_type,
            "icon": "fa-triangle-exclamation" if recall else cbv.BIZSTEP_ICON.get(e.biz_step, "fa-circle-dot"),
            "objects": " · ".join(parts), "lots": lots, "location": lo.label if lo else (rp.label if rp else ""),
            "read_point": rp.label if rp else "", "temp": temp, "objs": objs}

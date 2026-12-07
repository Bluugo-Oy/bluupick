# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Erän saldo toimijalla EPCIS-tapahtumista (tunnisteista, ei ajasta).

Erä syntyy sadonkorjuussa (ObjectEvent ADD commissioning) tai muunnoksen tuotoksena. Toimijan hallussa oleva määrä:

    + itse luotu (commissioning, muunnoksen tuotos)
    + vastaanotetut lavat: lavan sisältö (lavan kokoaminen, AggregationEvent ADD; muuten lähetyksen määrät)
    - lähetetty (lähetyksen määrät; pelkällä lavalla lavan sisältö, esim. terminaali lähettää lavan sellaisenaan)
    - muunnoksen syötteet (pakkaaminen)
    - myyty ja hävitetty (retail_selling, destroying)

Lavan kokoaminen ei muuta saldoa (erä on yhä samalla toimijalla). Määrät ovat erän omassa yksikössä: irtotavara kiloina,
pakkaukset kappaleina. Mobiili tarjoaa vain erät, joita on jäljellä, eikä anna kirjata enempää kuin on jäljellä.
"""
from __future__ import annotations

from collections import defaultdict

from .models import EventKey, LotRecall

EPS = 1e-6
OUT_STEPS = ("retail_selling", "destroying")


def sscc_contents(sscc: str) -> dict:
    """Lavan sisältö {lot_key: määrä}: uusin kokoaminen, muuten lähetyksen määrät."""
    agg = EventKey.objects.filter(key=sscc, role="parent", event__event_type="AggregationEvent", event__action="ADD") \
        .order_by("-event__event_time", "-event_id").first()
    if agg:
        rows = EventKey.objects.filter(event_id=agg.event_id, role="child").exclude(lot_key="")
    else:
        ship = EventKey.objects.filter(key=sscc, role="epc", event__biz_step="shipping").order_by("event__event_time", "event_id").first()
        rows = EventKey.objects.filter(event_id=ship.event_id, role="quantity").exclude(lot_key="") if ship else []
    out = defaultdict(float)
    for k in rows:
        out[k.lot_key] += float(k.qty or 0)
    return dict(out)


def balances(party) -> dict:
    """Toimijan erät ja jäljellä oleva määrä {lot_key: määrä}."""
    out = defaultdict(float)
    if party is None:
        return {}
    keys = EventKey.objects.filter(event__party=party).select_related("event")
    by_ev = defaultdict(list)
    for k in keys:
        by_ev[k.event_id].append(k)
    received, cache = set(), {}

    def contents(s):
        if s not in cache:
            cache[s] = sscc_contents(s)
        return cache[s]

    for ks in by_ev.values():
        e = ks[0].event
        qty = [k for k in ks if k.role == "quantity" and k.lot_key]
        ssccs = [k.key for k in ks if k.kind == "sscc" and k.role == "epc"]
        if e.event_type == "TransformationEvent":
            for k in ks:
                if k.lot_key and k.role == "output":
                    out[k.lot_key] += float(k.qty or 0)
                elif k.lot_key and k.role == "input":
                    out[k.lot_key] -= float(k.qty or 0)
        elif e.event_type == "AggregationEvent":
            continue
        elif e.biz_step == "commissioning":
            for k in qty:
                out[k.lot_key] += float(k.qty or 0)
        elif e.biz_step == "shipping":
            if qty:
                for k in qty:
                    out[k.lot_key] -= float(k.qty or 0)
            else:
                for s in ssccs:
                    for lk, q in contents(s).items():
                        out[lk] -= q
        elif e.biz_step == "receiving":
            for s in ssccs:
                if s in received:   # sama lava vastaanotettu kahdesti: lasketaan kerran
                    continue
                received.add(s)
                for lk, q in contents(s).items():
                    out[lk] += q
            if not ssccs:
                for k in qty:
                    out[k.lot_key] += float(k.qty or 0)
        elif e.biz_step in OUT_STEPS:
            for k in qty:
                out[k.lot_key] -= float(k.qty or 0)
    return {lk: round(q, 6) for lk, q in out.items()}


# ------------------------------------------------------------------ takaisinveto
def recalled_keys() -> set:
    return set(LotRecall.objects.values_list("lot_key", flat=True))


def recall_of(lot_key: str):
    return LotRecall.objects.filter(lot_key=lot_key).first()


def recalled_in(keys) -> list:
    """Takaisinvedetyt erät tapahtuman tunnisteissa: suoraan erinä tai lavan sisältönä (SSCC)."""
    rec = recalled_keys()
    if not rec:
        return []
    hit = set()
    for k in keys:
        if k.lot_key in rec:
            hit.add(k.lot_key)
        elif k.kind == "sscc":
            hit |= set(sscc_contents(k.key)) & rec
    return sorted(hit)


# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS 2.0 -kyselyt ja näkyvyys.

Näkyvyysperiaate (läpinäkyvyys ilman liikesalaisuuksien paljastamista):
  * Toimija näkee omat tapahtumansa ja tapahtumat, joissa se on lähettäjä tai vastaanottaja.
  * Lisäksi se näkee tapahtumat, jotka koskevat samoja lavoja (SSCC) tai eriä, joita se on käsitellyt.
  * Muiden toimijoiden kaupalliset viitteet (ostotilaus, lähetysluettelo) peitetään.
  * Viranomainen ja pääkäyttäjä näkevät kaiken.
"""
from __future__ import annotations

import copy

from django.db.models import Q

from core import cbv, gs1
from core.access import parties_of, sees_all

from .capture import parse_time
from .models import Event, EventKey

MASK = "••••••"


def visible(user, qs=None):
    qs = qs if qs is not None else Event.objects.all()
    if sees_all(user):
        return qs
    ps = parties_of(user)
    if not ps:
        return qs.none()
    glns = [p.gln for p in ps]
    own = Event.objects.filter(Q(party__in=ps) | Q(source_gln__in=glns) | Q(dest_gln__in=glns))
    # prosessin osallinen näkee koko prosessin: kaikki tapahtumat niiden mallien tuotteista, joissa sen toimija on osallisena
    from chain.models import ProcessModel
    from chain.engine import model_glns
    gtins = {it.gtin for m in ProcessModel.objects.filter(status="active").prefetch_related("items", "steps")
             if set(glns) & model_glns(m) for it in m.items.all()}
    if gtins:
        q = Q()
        for g in gtins:
            q |= Q(keys__lot_key__startswith=f"{g}|")
        own = Event.objects.filter(Q(id__in=own.values("id")) | q).distinct()
    keys = EventKey.objects.filter(event__in=own)
    ids = set(EventKey.objects.filter(key__in=keys.exclude(kind="lgtin").values("key")).values_list("event_id", flat=True))
    ids |= set(EventKey.objects.filter(lot_key__in=keys.exclude(lot_key="").values("lot_key")).values_list("event_id", flat=True))
    ids |= set(own.values_list("id", flat=True))
    return qs.filter(id__in=ids)


def mask(ev: Event, user) -> dict:
    """Tapahtuman JSON katsojalle: muiden toimijoiden kaupalliset viitteet peitetty."""
    doc = copy.deepcopy(ev.doc)
    if sees_all(user):
        return doc
    if _own(ev, user):
        return doc
    for b in doc.get("bizTransactionList", []):
        b["bizTransaction"] = MASK
    for k in list(doc):
        if k.startswith("bg:") and k in ("bg:price", "bg:contract", "bg:supplierNote"):
            doc[k] = MASK
    return doc


def is_masked(ev: Event, user) -> bool:
    if sees_all(user):
        return False
    return not _own(ev, user) and bool(ev.doc.get("bizTransactionList"))


def _own(ev: Event, user) -> bool:
    """Tapahtuma on käyttäjän oman toimijan kirjaama, lähettämä tai vastaanottama."""
    return any(ev.party_id == p.id or p.gln in (ev.source_gln, ev.dest_gln) for p in parties_of(user))


def apply_params(qs, params) -> tuple:
    """EPCIS 2.0 REST -kyselyparametrit (osajoukko) + käyttöliittymän suodattimet."""
    g = params.get
    errors = []
    if g("eventType"):
        qs = qs.filter(event_type__in=g("eventType").split(","))
    for p, f in (("GE_eventTime", "event_time__gte"), ("LT_eventTime", "event_time__lt"),
                 ("GE_recordTime", "record_time__gte"), ("LT_recordTime", "record_time__lt")):
        if g(p):
            try:
                qs = qs.filter(**{f: parse_time(g(p))})
            except ValueError:
                errors.append(f"{p}: not ISO 8601")
    if g("EQ_bizStep"):
        qs = qs.filter(biz_step__in=[cbv.short(x) for x in g("EQ_bizStep").split(",")])
    if g("EQ_disposition"):
        qs = qs.filter(disposition__in=[cbv.short(x) for x in g("EQ_disposition").split(",")])
    if g("EQ_action"):
        qs = qs.filter(action__in=g("EQ_action").split(","))
    if g("EQ_readPoint"):
        qs = qs.filter(read_point__in=[gs1.normalize(x) for x in g("EQ_readPoint").split(",")])
    if g("EQ_bizLocation"):
        qs = qs.filter(biz_location__in=[gs1.normalize(x) for x in g("EQ_bizLocation").split(",")])
    for p, roles in (("MATCH_epc", ["epc", "child"]), ("MATCH_parentID", ["parent"]),
                     ("MATCH_inputEPC", ["input"]), ("MATCH_outputEPC", ["output"]),
                     ("MATCH_anyEPC", None), ("MATCH_epcClass", ["quantity", "child", "input", "output"]),
                     ("MATCH_anyEPCClass", None)):
        if g(p):
            vals = [gs1.normalize(x) for x in g(p).split(",")]
            kq = EventKey.objects.filter(key__in=vals)
            if roles:
                kq = kq.filter(role__in=roles)
            qs = qs.filter(id__in=kq.values("event_id"))
    if g("EQ_eventID"):
        qs = qs.filter(event_id__in=g("EQ_eventID").split(","))
    # käyttöliittymän lisäsuodattimet
    if g("party"):
        qs = qs.filter(party_id=g("party"))
    if g("loc"):  # sijainti: lukupiste tai liiketoimintasijainti (Toimijat ja sijainnit -taulukosta)
        lo = gs1.normalize(g("loc"))
        qs = qs.filter(Q(read_point=lo) | Q(biz_location=lo))
    if g("stage"):
        qs = qs.filter(stage=g("stage"))
    if g("gtin"):
        gt = gs1.gtin14(g("gtin"))
        qs = qs.filter(id__in=EventKey.objects.filter(Q(lot_key__startswith=gt + "|") | Q(key__contains=f"/01/{gt}")).values("event_id"))
    if g("lot"):
        qs = qs.filter(id__in=EventKey.objects.filter(lot_key__endswith="|" + g("lot")).values("event_id"))
    if g("alert") == "1":
        qs = qs.filter(temp_alert=True)
    if g("via"):
        qs = qs.filter(via=g("via"))
    if g("q"):
        q = g("q").strip()
        sc = gs1.parse_scan(q)
        key = None
        if "00" in sc:
            key = gs1.dl_sscc(sc["00"])
        elif "01" in sc and "10" in sc:
            key = gs1.dl_lgtin(sc["01"], sc["10"])
        if key:
            qs = qs.filter(id__in=EventKey.objects.filter(key=gs1.normalize(key)).values("event_id"))
        else:
            qs = qs.filter(Q(event_id__icontains=q) | Q(id__in=EventKey.objects.filter(
                Q(key__icontains=q) | Q(lot_key__icontains=q)).values("event_id")))
    return qs, errors

# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Tilaukset: uudet tapahtumat lähetetään kumppanien EPCIS-järjestelmiin (push).

Lähetys tehdään taustasäikeessä, jotta vastaanotto ei odota kumppania.
Jokainen lähetys kirjataan (Delivery), ja HMAC-allekirjoitus kulkee otsakkeessa
GS1-Signature, jos tilaukselle on annettu salaisuus.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import urllib.request

from django.db import close_old_connections, transaction

from .models import Delivery, Subscription

log = logging.getLogger(__name__)


def _send(sub_id: int, event_ids: list[int]):
    from .capture import document
    from .models import Event
    from .query import apply_params
    from .xmlio import document_xml
    close_old_connections()
    try:
        sub = Subscription.objects.get(id=sub_id)
        qs = Event.objects.filter(id__in=event_ids)
        if sub.party.stage not in ("authority", "network"):
            from django.db.models import Q
            p = sub.party
            qs = qs.filter(Q(party=p) | Q(source_gln=p.gln) | Q(dest_gln=p.gln))
        qs, _ = apply_params(qs, sub.query or {})
        events = [e.doc for e in qs.order_by("event_time")]
        if not events:
            return
        if sub.fmt == "xml":
            body, ctype = document_xml(events, query=True).encode(), "application/xml"
        else:
            d = document(events)
            d["type"] = "EPCISQueryDocument"
            d["epcisBody"] = {"queryResults": {"queryName": "SimpleEventQuery", "subscriptionID": str(sub.id),
                                               "resultsBody": {"eventList": events}}}
            body, ctype = json.dumps(d, ensure_ascii=False).encode(), "application/ld+json"
        headers = {"Content-Type": ctype, "GS1-EPCIS-Version": "2.0.0", "GS1-CBV-Version": "2.0.0",
                   "User-Agent": "Bluupick/1.0"}
        if sub.secret:
            headers["GS1-Signature"] = hmac.new(sub.secret.encode(), body, hashlib.sha256).hexdigest()
        from .peers import _OPENER, url_problem
        problem = url_problem(sub.url)
        if problem:
            Delivery.objects.create(subscription=sub, n_events=len(events), status=0, ok=False, error=problem)
            return
        req = urllib.request.Request(sub.url, data=body, headers=headers, method="POST")
        try:
            with _OPENER.open(req, timeout=10) as r:
                Delivery.objects.create(subscription=sub, n_events=len(events), status=r.status, ok=200 <= r.status < 300)
        except Exception as e:  # noqa: BLE001 – kirjataan kaikki lähetysvirheet
            Delivery.objects.create(subscription=sub, n_events=len(events), status=getattr(e, "code", 0) or 0,
                                    ok=False, error=str(e)[:290])
    finally:
        close_old_connections()


def notify(job, sync: bool = False):
    from .peers import push_all
    push_all(sync=sync)   # Bluupick-yhteydet: ketjun uudet tapahtumat toisiin järjestelmiin
    ids = list(job.events.values_list("id", flat=True))
    for sub in Subscription.objects.filter(active=True):
        if sync:
            _send(sub.id, ids)
        else:
            transaction.on_commit(lambda sid=sub.id: threading.Thread(target=_send, args=(sid, ids), daemon=True).start())

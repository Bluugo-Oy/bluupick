# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Bluupick-rajapinnat: kaksi Bluupick-järjestelmää keskustelee keskenään.

Jokaisella toimijalla voi olla oma järjestelmänsä. Yhteys = toimija + toisen järjestelmän osoite + token,
jonka toinen järjestelmä on luonut meidän toimijallemme. Kun yhteys lisätään, kättely (hello) luo
vastayhteyden toiseen päähän automaattisesti, joten asetus tehdään vain toisessa päässä.

Mitä kulkee (automaattisesti jokaisen kirjauksen jälkeen ja "Synkronoi nyt" -painikkeella):
  * tapahtumat: toimijan omat sekä kaikkien sen käsittelemien erien ketjut ylä- ja alavirtaan
    (sama sukupuu, josta prosessisivu kootaan) – vastaanottaja rakentaa prosessikuvan itse
  * muiden toimijoiden kaupalliset viitteet peitetään (query.mask-periaate)
  * perustiedot, joihin tapahtumat viittaavat (toimijat, sijainnit, tuotteet): luodaan vain puuttuvat
  * omat prosessimallit, joissa toimija on osallisena (ei sopimista: malli on käytössä heti; vastaanottaja
    ei kirjoita omaa malliaan yli)
Toisesta järjestelmästä saatua tapahtumaa ei lähetetä takaisin (PeerEvent in), mutta se välitetään
eteenpäin muille yhteyksille, joiden ketjuun se kuuluu. Ajasta ei päätellä mitään: järjestys ja
ketju tulevat tunnisteista.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import http.client
import ssl
import threading
import urllib.error
import urllib.request

from django.conf import settings
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone

from core import gs1
from core.models import Location, Party, TradeItem

from .models import Event, EventKey, Peer, PeerEvent, PeerLog
from .query import MASK

log = logging.getLogger(__name__)

FORMAT = "bluugo-peer/1"
CHUNK = 400
KEY_NAME = "Bluupick"
_locks: dict[int, threading.Lock] = {}


class PeerError(Exception):
    pass


def is_http_url(url: str) -> bool:
    """Palvelin kutsuu vain http(s)-osoitteita (ei file:, ftp: tms.)."""
    from urllib.parse import urlsplit
    u = urlsplit((url or "").strip())
    return u.scheme in ("http", "https") and bool(u.netloc)


def _private_ip(ip) -> bool:
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
            or ip.is_unspecified or (ip.version == 6 and ip.ipv4_mapped is not None and _private_ip(ip.ipv4_mapped)))


def url_problem(url: str) -> str:
    """Tyhjä, jos palvelin saa kutsua osoitetta; muuten syy. Estää sisäverkon, loopbackin ja pilven
    metadata-osoitteet (SSRF), ellei BEPCIS_ALLOW_PRIVATE_URLS (paikallinen kehitys) salli niitä. Nimi ratkaistaan
    ja jokainen osoite tarkistetaan, myös IPv6."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit
    if not is_http_url(url):
        return "only http(s) addresses"
    if settings.ALLOW_PRIVATE_URLS:
        return ""
    host = urlsplit(url.strip()).hostname or ""
    if host.lower() in ("localhost",) or host.endswith(".localhost"):
        return "internal address"
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return "address cannot be resolved"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if _private_ip(ip):
            return "internal address"
    return ""


def base_url(url: str) -> str:
    """Hyväksy osoite muodossa https://palvelin, …/epcis/2.0 tai …/epcis/2.0/."""
    u = (url or "").strip().rstrip("/")
    for tail in ("/epcis/2.0", "/epcis"):
        if u.endswith(tail):
            u = u[: -len(tail)]
    return u


def _guarded_connection(address, timeout=None, source_address=None):
    """Yhdistä vain tarkistettuihin osoitteisiin: nimi ratkaistaan kerran ja yhteys avataan suoraan ratkaistuun IP:hen,
    joten nimen vaihtuminen tarkistuksen jälkeen (DNS rebinding) ei ohjaa kutsua sisäverkkoon. Välityspalvelimen kautta
    (HTTP(S)_PROXY) yhteys menee välityspalvelimelle, jonka osoite on ylläpitäjän valinta."""
    import ipaddress
    import socket
    host, port = address
    if settings.ALLOW_PRIVATE_URLS or urllib.request.getproxies():
        return socket.create_connection(address, timeout, source_address)
    last = OSError("address cannot be resolved")
    for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(info[4][0])
        if _private_ip(ip):
            raise OSError("internal address")
        try:
            return socket.create_connection((info[4][0], port), timeout, source_address)
        except OSError as e:
            last = e
    raise last


class _GuardedHTTP(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _guarded_connection


class _GuardedHTTPS(http.client.HTTPSConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _guarded_connection


class _GuardedHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    def http_open(self, req):
        return self.do_open(_GuardedHTTP, req)

    def https_open(self, req):
        return self.do_open(_GuardedHTTPS, req, context=ssl.create_default_context())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect, _GuardedHandler)   # ei seurata uudelleenohjauksia


def _call(peer_url: str, token: str, path: str, payload: dict | None = None, timeout: int = 60) -> dict:
    body = json.dumps(payload or {}, ensure_ascii=False, default=str).encode()
    req = urllib.request.Request(f"{base_url(peer_url)}/epcis/2.0/bluugo/{path}", data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {token}", "User-Agent": "Bluupick/1.0",
        "GS1-EPCIS-Version": "2.0.0"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read()).get("detail", "")
        except Exception:  # noqa: BLE001 – virheen runko voi olla mitä tahansa
            pass
        raise PeerError(f"HTTP {e.code} {detail}".strip())
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise PeerError(str(getattr(e, "reason", e)))


# ------------------------------------------------------------------ mitä toimija saa
def scope_ids(party: Party) -> set[int]:
    """Toimijan omat tapahtumat + sen käsittelemien kuluttajaerien koko ketju (sukupuu ylä- ja alavirtaan)."""
    from . import trace
    own = Event.objects.filter(Q(party=party) | Q(source_gln=party.gln) | Q(dest_gln=party.gln))
    ids = set(own.values_list("id", flat=True))
    keys = EventKey.objects.filter(event_id__in=ids)
    lks = set(keys.exclude(lot_key="").values_list("lot_key", flat=True))
    ssccs = set(keys.filter(kind="sscc").values_list("key", flat=True))
    if ssccs:   # lavan sisältö -> erät
        agg = EventKey.objects.filter(key__in=ssccs, role="parent", event__action="ADD").values("event_id")
        lks |= set(EventKey.objects.filter(event_id__in=agg, role="child").exclude(lot_key="").values_list("lot_key", flat=True))
    out = set(EventKey.objects.filter(role="output", lot_key__in=lks, event__event_type="TransformationEvent")
              .values_list("lot_key", flat=True))
    rest = lks - out
    if rest:    # raaka-aine-erä -> kuluttajaerät, joihin se on pakattu
        tr = EventKey.objects.filter(lot_key__in=rest, role="input").values("event_id")
        out |= set(EventKey.objects.filter(event_id__in=tr, role="output").exclude(lot_key="").values_list("lot_key", flat=True))
    for lk in sorted(out):
        g, lot = trace.split_key(lk)
        ids |= {e.id for e in trace.process(g, lot)["events"]}
    return ids


def masked_doc(ev: Event, party: Party) -> dict:
    """Muiden toimijoiden kaupalliset viitteet peitetään, kuten käyttöliittymässä."""
    if ev.party_id == party.id or party.gln in (ev.source_gln, ev.dest_gln) or party.stage == "authority":
        return ev.doc
    doc = copy.deepcopy(ev.doc)
    for b in doc.get("bizTransactionList", []):
        b["bizTransaction"] = MASK
    for k in ("bg:price", "bg:contract", "bg:supplierNote"):
        if k in doc:
            doc[k] = MASK
    return doc


# ------------------------------------------------------------------ perustiedot
def _party_row(p: Party) -> dict:
    return {"gln": p.gln, "name": p.name, "gcp": p.gcp, "stage": p.stage, "city": p.city, "region": p.region,
            "lat": p.lat, "lon": p.lon, "description": p.description, "color": p.color, "business_id": p.business_id,
            "certifications": p.certifications, "public": p.public, "active": p.active}


def master_for(events: list[Event], models: list[dict]) -> dict:
    """Tapahtumien ja mallien viittaamat toimijat, sijainnit ja tuotteet."""
    glns, gtins = set(), set()
    for e in events:
        glns |= {g for g in (e.source_gln, e.dest_gln, gs1.gln_of(e.read_point), gs1.gln_of(e.biz_location)) if g}
        if e.party_id:
            glns.add(e.party.gln)
    for k in EventKey.objects.filter(event__in=events).values_list("key", "lot_key"):
        g = gs1.gtin_of(k[0]) or (k[1].split("|")[0] if k[1] else None)
        if g:
            gtins.add(gs1.gtin14(g))
    for m in models:
        glns |= set(m["definition"].get("participants") or [])
        gtins |= set(m["definition"].get("items") or [])
    items, seen = [], set()
    todo = list(TradeItem.objects.filter(gtin__in=gtins).select_related("owner", "contains"))
    while todo:
        it = todo.pop()
        if it.gtin in seen:
            continue
        seen.add(it.gtin)
        items.append(it)
        if it.contains_id:
            todo.append(it.contains)
        todo.extend(it.parents.select_related("owner", "contains"))
    glns |= {it.owner.gln for it in items}
    locs = list(Location.objects.filter(gln__in=glns).select_related("party"))
    glns |= {lo.party.gln for lo in locs}
    parties = Party.objects.filter(gln__in=glns)
    return {
        "parties": [_party_row(p) for p in parties],
        "locations": [{"party": lo.party.gln, "gln": lo.gln, "ext": lo.ext, "name": lo.name, "kind": lo.kind,
                       "lat": lo.lat, "lon": lo.lon, "attrs": lo.attrs, "area": lo.area} for lo in locs],
        "items": [{"gtin": it.gtin, "owner": it.owner.gln, "name": it.name, "brand": it.brand, "level": it.level,
                   "berry": it.berry, "contains": it.contains.gtin if it.contains_id else "", "contains_qty": it.contains_qty,
                   "net_g": it.net_g, "temp_class": it.temp_class, "shelf_days": it.shelf_days,
                   "description": it.description, "attrs": it.attrs, "color": it.color, "active": it.active}
                  for it in sorted(items, key=lambda i: i.gtin)],
    }


def _area(v):
    """Toisesta järjestelmästä tullut geoalue tarkistetaan kuten käyttäjän syöttämä; virheellinen jätetään pois."""
    from core import geo
    try:
        return geo.parse_area(json.dumps(v)) if v else None
    except geo.AreaError:
        return None


def apply_master(md: dict) -> int:
    """Luo puuttuvat toimijat, sijainnit ja tuotteet. Olemassa olevia ei muuteta: oma tieto on määräävä."""
    n = 0
    for r in md.get("parties") or []:
        if not r.get("gln") or Party.objects.filter(gln=r["gln"]).exists():
            continue
        Party.objects.create(**{k: r.get(k) for k in ("gln", "name", "gcp", "stage", "city", "region", "lat", "lon",
                                                       "description", "color", "business_id", "certifications",
                                                       "public", "active") if r.get(k) is not None})
        n += 1
    owners = {p.gln: p for p in Party.objects.all()}
    for r in md.get("locations") or []:
        if r.get("party") not in owners or Location.objects.filter(gln=r.get("gln"), ext=r.get("ext") or "").exists():
            continue
        Location.objects.create(party=owners[r["party"]], gln=r["gln"], ext=r.get("ext") or "", name=r.get("name") or {},
                                kind=r.get("kind") or "office", lat=r.get("lat"), lon=r.get("lon"), attrs=r.get("attrs") or {},
                                area=_area(r.get("area")))
        n += 1
    created = []
    for r in md.get("items") or []:
        if r.get("owner") not in owners or TradeItem.objects.filter(gtin=r.get("gtin")).exists():
            continue
        created.append((TradeItem.objects.create(
            gtin=r["gtin"], owner=owners[r["owner"]], name=r.get("name") or {}, brand=r.get("brand") or "",
            level=r.get("level") or "consumer", berry=r.get("berry") or "", contains_qty=r.get("contains_qty") or 0,
            net_g=r.get("net_g") or 0, temp_class=r.get("temp_class") or "fresh", shelf_days=r.get("shelf_days") or 5,
            description=r.get("description") or {}, attrs=r.get("attrs") or {}, color=r.get("color") or "#c2185b",
            active=r.get("active", True)), r.get("contains")))
        n += 1
    for it, inner in created:
        if inner:
            it.contains = TradeItem.objects.filter(gtin=inner).first()
            it.save()
    return n


# ------------------------------------------------------------------ prosessimallit
def models_for(party: Party) -> list[dict]:
    from chain import exchange
    from chain.models import ProcessModel
    return [exchange.export(m) for m in ProcessModel.objects.filter(origin="local").order_by("code", "version")
            if party.gln in (m.participants or [])]


def apply_models(docs: list[dict]) -> tuple[int, list[str]]:
    from chain import exchange
    n, errors = 0, []
    for d in docs or []:
        try:
            with transaction.atomic():
                _m, what = exchange.import_doc(d)
            n += what != "kept"   # oma samanniminen malli on määräävä
        except exchange.ExchangeError as e:
            errors.append(f"{(d.get('definition') or {}).get('code')}: {e}")
    return n, errors


# ------------------------------------------------------------------ lähetys
def push(peer: Peer, force_models: bool = False) -> dict:
    """Lähetä toiseen järjestelmään kaikki ketjuun kuuluva, mitä siellä ei vielä ole."""
    lock = _locks.setdefault(peer.id, threading.Lock())
    with lock:
        scope = scope_ids(peer.party)
        # tunnetut vasta ketjun jälkeen: laskennan aikana saapunut tapahtuma on jo merkitty "saaduksi"
        known = set(PeerEvent.objects.filter(peer=peer).values_list("event_id", flat=True))
        todo = sorted(scope - known)
        models = models_for(peer.party)
        sig = hashlib.sha256(json.dumps(models, sort_keys=True, default=str).encode()).hexdigest()
        send_models = force_models or sig != peer.models_sig
        sent = n_master = 0
        try:
            if not todo and send_models:
                r = _call(peer.url, peer.token, "inbox", {"format": FORMAT, "masterdata": master_for([], models),
                                                          "models": models, "events": []})
                n_master += r.get("masterCreated", 0)
            for i in range(0, len(todo), CHUNK):
                evs = list(Event.objects.filter(id__in=todo[i:i + CHUNK]).select_related("party").order_by("event_time", "id"))
                ms = models if send_models and i == 0 else []
                r = _call(peer.url, peer.token, "inbox", {
                    "format": FORMAT, "masterdata": master_for(evs, ms), "models": ms,
                    "events": [masked_doc(e, peer.party) for e in evs]})
                PeerEvent.objects.bulk_create([PeerEvent(peer=peer, event=e, direction="out") for e in evs], ignore_conflicts=True)
                sent += len(evs)
                n_master += r.get("masterCreated", 0)
            peer.last_ok, peer.last_error = True, ""
            if send_models:
                peer.models_sig = sig
            if sent or send_models:
                PeerLog.objects.create(peer=peer, direction="out", n_events=sent, n_models=len(models) if send_models else 0,
                                       n_master=n_master)
        except PeerError as e:
            peer.last_ok, peer.last_error = False, str(e)[:290]
            PeerLog.objects.create(peer=peer, direction="out", n_events=sent, ok=False, error=peer.last_error)
        peer.last_sync = timezone.now()
        peer.save(update_fields=["last_ok", "last_error", "last_sync", "models_sig"])
        return {"sent": sent, "ok": peer.last_ok, "error": peer.last_error}


def _push_bg(peer_id: int, force_models: bool = False):
    close_old_connections()
    try:
        peer = Peer.objects.select_related("party").filter(id=peer_id, active=True).first()
        if peer:
            push(peer, force_models)
    except Exception:  # noqa: BLE001 – taustasäie ei saa kaataa mitään
        log.exception("peer push failed")
    finally:
        close_old_connections()


def push_all(sync: bool = False, party: Party | None = None):
    peers = Peer.objects.filter(active=True)
    if party is not None:
        peers = peers.filter(party=party)
    for pid in peers.values_list("id", flat=True):
        if sync:
            _push_bg(pid)
        else:
            transaction.on_commit(lambda pid=pid: threading.Thread(target=_push_bg, args=(pid,), daemon=True).start())


# ------------------------------------------------------------------ yhteyden luonti ja vastaanotto
def connect(party: Party, url: str, token: str, our_url: str | None = None) -> tuple[Peer, str]:
    """Tallenna yhteys ja tee kättely: toinen pää saa meidän osoitteemme ja tokenin ja luo vastayhteyden."""
    from .models import ApiKey
    url = base_url(url)
    if url_problem(url):
        raise PeerError(f"URL not allowed: {url_problem(url)}")
    ApiKey.objects.filter(party=party, name=KEY_NAME, active=True).update(active=False)
    _key, back_token = ApiKey.make(party, KEY_NAME)
    peer, _c = Peer.objects.update_or_create(party=party, url=url, defaults={"token": token.strip(), "active": True})
    try:
        r = _call(url, peer.token, "hello", {"format": FORMAT, "url": base_url(our_url or settings.PUBLIC_URL),
                                             "token": back_token}, timeout=20)
        note = r.get("you", {}).get("name", "")
        peer.last_ok, peer.last_error = True, ""
    except PeerError as e:
        note = ""
        peer.last_ok, peer.last_error = False, str(e)[:290]
    peer.save()
    return peer, note


def disconnect(peer: Peer):
    """Yhteys pois: toisen pään token mitätöidään, eikä tapahtumia enää lähetetä."""
    from .models import ApiKey
    ApiKey.objects.filter(party=peer.party, name=KEY_NAME, active=True).update(active=False)
    peer.delete()


def hello(sender: Party, data: dict) -> Peer:
    url = base_url(data.get("url", ""))
    if url_problem(url) or not data.get("token"):
        raise PeerError("url and token are required" if not data.get("token") else f"URL not allowed: {url_problem(url)}")
    peer, _c = Peer.objects.update_or_create(party=sender, url=url, defaults={"token": data["token"], "active": True})
    return peer


def receive(sender: Party, data: dict) -> dict:
    """Toisen Bluupick-järjestelmän lähetys: perustiedot -> prosessimallit -> tapahtumat."""
    from .capture import capture, clear_cache, document
    if data.get("format") != FORMAT:
        raise PeerError("not a Bluupick peer message")
    peer = Peer.objects.filter(party=sender, active=True).first()
    with transaction.atomic():
        n_master = apply_master(data.get("masterdata") or {})
        clear_cache()
        n_models, model_errors = apply_models(data.get("models") or [])
    events = data.get("events") or []
    with transaction.atomic():   # tallennus ja "saatu"-merkintä yhdessä: rinnakkainen lähetys ei kaiu takaisin
        job = capture(document(events), via="peer", party=None) if events else None
        if peer:
            ids = [e.get("eventID") for e in events if e.get("eventID")]
            got = Event.objects.filter(event_id__in=ids)
            PeerEvent.objects.bulk_create([PeerEvent(peer=peer, event=e, direction="in") for e in got], ignore_conflicts=True)
            PeerLog.objects.create(peer=peer, direction="in", n_events=job.n_events if job else 0, n_models=n_models,
                                   n_master=n_master, ok=not (job and job.n_failed) and not model_errors,
                                   error="; ".join(model_errors)[:290])
        if job and job.n_events:
            from .subscriptions import notify
            notify(job)   # välitys eteenpäin muille yhteyksille ja tilauksille (ei takaisin lähettäjälle)
    return {"eventsCaptured": job.n_events if job else 0, "eventsFailed": job.n_failed if job else 0,
            "errors": (job.errors if job else [])[:20], "masterCreated": n_master, "modelsImported": n_models,
            "modelErrors": model_errors}

# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from __future__ import annotations

import base64
import json
import logging
from collections import Counter, defaultdict

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.middleware.csrf import CsrfViewMiddleware
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core import cbv, finmap, gs1
from core.access import has_menu, menu_required, parties_of, party_of, sees_all
from core.i18n import loc
from core.models import Location, Party, TradeItem

from . import stock, trace
from .capture import CaptureError, capture, content_hash, document
from . import peers
from .models import ApiKey, CaptureJob, Delivery, Event, Peer, PeerLog, Subscription
from .present import describe

log = logging.getLogger(__name__)
from .query import apply_params, is_masked, mask, visible
from .xmlio import document_xml

EPCIS_HEADERS = {"GS1-EPCIS-Version": "2.0.0", "GS1-CBV-Version": "2.0.0", "GS1-Extensions": "bg=https://bluugo.fi/epcis/voc/"}


# ------------------------------------------------------------------ monitori
@menu_required("monitor")
def monitor(request):
    base = visible(request.user)
    qs, errors = apply_params(base, request.GET)
    counts = dict(base.values_list("stage").annotate(n=Count("id")))
    stage_f = request.GET.get("stage", "")
    page = Paginator(qs.select_related("party").order_by("-event_time", "-id"), 40).get_page(request.GET.get("page"))
    # kohde prosesseissa: tuote ja kirjaaja kuuluvat käytössä olevaan prosessiin, muuten huomio riville
    from chain import engine as chain_engine
    idx = chain_engine.target_index()
    page.object_list = list(page.object_list)
    for e in page.object_list:
        e.target_note = chain_engine.target_problem(e, idx)
    q = request.GET.copy()
    q.pop("page", None)
    q.pop("partial", None)
    ctx = {
        "title": _("EPCIS monitor"), "page": page, "total": qs.count(), "f": request.GET, "qs": q.urlencode(),
        "stages": _monitor_stages(counts, stage_f),
        "parties": Party.objects.exclude(stage="authority") if sees_all(request.user) else Party.objects.filter(id__in=base.values("party_id")),
        "event_types": cbv.EVENT_TYPES, "biz_steps": [(k, v) for k, v in cbv.BIZ_STEPS.items() if k in set(base.values_list("biz_step", flat=True))],
        "products": TradeItem.objects.all(), "errors": errors,
        "loc": _loc_filter(request.GET.get("loc", "")),
        "vias": [("api", "API"), ("peer", "Bluupick"), ("mobile", _("Mobile")), ("upload", _("File"))],
    }
    if request.headers.get("HX-Request") and request.GET.get("partial"):
        return render(request, "epcis/_rows.html", ctx)
    return render(request, "epcis/monitor.html", ctx)


def _monitor_stages(counts, stage_f):
    """Vaihesirut: vain vaiheet, joilla on tapahtumia tai aktiivinen rooli (ei kiinteää esimerkkiketjua).
    Nimi ja ikoni roolista, jos vaiheelle on luotu rooli."""
    from core.models import Role
    roles = {}
    for r in Role.objects.filter(active=True).exclude(stage="").order_by("order"):
        roles.setdefault(r.stage, r)
    out = []
    for k, lbl, ic, _c in cbv.STAGES:
        if k == "consumer" or not (counts.get(k) or k in roles or stage_f == k):
            continue
        r = roles.get(k)
        out.append({"key": k, "label": r.label if r else lbl, "icon": r.icon if r else ic, "n": counts.get(k, 0), "on": stage_f == k})
    return out


def _loc_filter(uri):
    """Monitorin sijaintisuodattimen nimi: sijainnin nimi tai pelkkä tunniste."""
    if not uri:
        return None
    ai = gs1.parse_dl(gs1.normalize(uri)) or {}
    lo = Location.objects.select_related("party").filter(gln=ai.get("414", ""), ext=ai.get("254", "")).first()
    return {"uri": uri, "label": f"{lo.party.name} · {lo.label}" if lo else uri}


def _target_note(e):
    from chain import engine as chain_engine
    return chain_engine.target_problem(e, chain_engine.target_index())


def _event_ctx(request, e):
    doc = mask(e, request.user)
    lots = trace.resolve_lots(e)
    return {"e": e, "d": describe(e), "doc": doc, "masked": is_masked(e, request.user), "lots": lots[:12],
            "lot_items": [(lk, TradeItem.objects.filter(gtin=lk.split("|")[0]).first(), lk.split("|")[1]) for lk in lots[:12]],
            "intact": content_hash(e.doc) == e.content_hash, "xml": document_xml([doc]),
            "target_note": _target_note(e), "can_delete": request.user.is_superuser,
            "urn_doc": None}


@menu_required("monitor")
def event_detail(request, pk):
    e = get_object_or_404(visible(request.user).select_related("party", "capture"), pk=pk)
    ctx = _event_ctx(request, e)
    if request.headers.get("HX-Request"):
        return render(request, "epcis/_event.html", ctx)
    ctx["title"] = describe(e)["title"]
    return render(request, "epcis/event.html", ctx)


@menu_required("monitor")
@require_POST
def event_delete(request, pk):
    """Pääkäyttäjä poistaa vastaanotetun tapahtuman (esim. virheellinen kirjaus). Tunnisteindeksi poistuu mukana,
    joten prosessit ja erät lasketaan uudelleen ilman sitä. Muihin instansseihin jo välitetty kopio ei poistu."""
    if not request.user.is_superuser:
        raise PermissionDenied
    e = get_object_or_404(Event, pk=pk)
    log.warning("event deleted by %s: %s %s %s", request.user.username, e.event_id, e.event_type, e.biz_step)
    lots = set(e.keys.exclude(lot_key="").values_list("lot_key", flat=True)) if e.disposition == "recalled" else set()
    e.delete()
    if lots:   # takaisinvetosanoman poisto perkaa takaisinvedon, ellei erällä ole toista takaisinvetosanomaa
        from .models import EventKey, LotRecall
        left = set(EventKey.objects.filter(lot_key__in=lots, event__disposition="recalled").values_list("lot_key", flat=True))
        LotRecall.objects.filter(lot_key__in=lots - left).delete()
    messages.success(request, _("The event was deleted. Processes were updated accordingly."))
    return redirect("epcis:monitor")


@menu_required("monitor")
def event_process(request, pk):
    """'Näytä prosessi' monitorista: tapahtumaan liittyvä kuluttajaerä."""
    e = get_object_or_404(visible(request.user), pk=pk)
    allowed = set(_lots_for(request.user))
    lots = [lk for lk in trace.resolve_lots(e) if lk in allowed]
    if not lots:
        messages.info(request, _("This event is not linked to any consumer lot yet."))
        return redirect("epcis:monitor")
    g, lot = trace.split_key(lots[0])
    return redirect(reverse("epcis:process", args=[g, lot]) + f"?event={e.id}")


# ------------------------------------------------------------------ prosessit
def _models_for(user) -> list:
    """Käytössä olevat prosessimallit, joihin käyttäjällä on oikeus: kaiken näkevä rooli näkee kaikki,
    muut vain mallit, joiden osallisiin jokin käyttäjän toimijoista kuuluu. Ei oletusprosessia."""
    from chain.models import ProcessModel
    models = list(ProcessModel.objects.filter(status="active").prefetch_related("items", "steps").order_by("code"))
    if not sees_all(user):
        from chain.engine import model_glns
        glns = {p.gln for p in parties_of(user)}
        models = [m for m in models if glns & model_glns(m)]   # mukana yhdessäkin vaiheessa -> koko prosessi
    return models


def _model_gtins(user) -> set:
    return set(TradeItem.objects.filter(process_models__in=[m.pk for m in _models_for(user)]).values_list("gtin", flat=True))


def _lots_for(user):
    """Prosessin osallinen näkee koko prosessin: kaikki niiden mallien erät, joiden osallisiin sen toimija kuuluu."""
    gtins = _model_gtins(user)
    return [lk for lk in trace.consumer_lots() if trace.split_key(lk)[0] in gtins]


@menu_required("process")
def processes(request):
    rows, counts = [], Counter()
    berry = request.GET.get("berry", "")
    status = request.GET.get("status", "")
    model_f = request.GET.get("model", "")
    models = _models_for(request.user)
    per_model = {m.code: Counter() for m in models}
    q = (request.GET.get("q") or "").strip().lower()
    for lk in _lots_for(request.user):
        g, lot = trace.split_key(lk)
        d = trace.process(g, lot)
        counts[d["status"]] += 1
        if d["model"]["code"] in per_model:
            per_model[d["model"]["code"]][d["status"]] += 1
        if model_f and d["model"]["code"] != model_f:
            continue
        if d["item"] and berry and d["item"].berry != berry:
            continue
        if status and d["status"] != status:
            continue
        if q and q not in lot.lower() and q not in (d["item"].label.lower() if d["item"] else "") and \
                not any(q in h["lot"].lower() for h in d["harvests"]):
            continue
        steps = [st for st in d["steps"] if st["key"] not in ("_other", "_recall") and st["state"] != "skipped"]   # erän reitin vaiheet prosessimallista
        rows.append({"d": d, "recall": stock.recall_of(lk), "pips": trace.stage_pips(d), "total": len(steps),
                     "done": sum(1 for st in steps if st["state"] in ("done", "current"))})
    rows.sort(key=lambda r: ({"fail": 0, "warn": 1, "ok": 2}[r["d"]["status"]], -(r["d"]["packed_at"].timestamp() if r["d"]["packed_at"] else 0)))
    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    qd = request.GET.copy()
    qd.pop("page", None)
    st_meta = [("ok", _("Origin verified"), "fa-circle-check"), ("warn", _("Attention"), "fa-triangle-exclamation"),
               ("fail", _("Not verified"), "fa-circle-xmark")]
    return render(request, "epcis/processes.html", {
        "title": _("Processes"), "page": page, "counts": [(k, l, i, counts[k]) for k, l, i in st_meta], "f": request.GET,
        "qs": qd.urlencode(), "berries": TradeItem.objects.filter(level="consumer", gtin__in=_model_gtins(request.user)), "total": len(rows),
        "can_models": has_menu(request.user, "process_models"),
        "models": [{"m": m, "n": sum(per_model[m.code].values()), "st": per_model[m.code],
                    "parties": [p.name for p in Party.objects.filter(gln__in=m.participants or [])]} for m in models]})


@menu_required("process")
def process(request, gtin, lot):
    lk = trace.lot_key(gtin, lot)
    if lk not in _lots_for(request.user):
        raise Http404
    d = trace.process(gtin, lot)
    lanes = []
    stage_of_gln = dict(Party.objects.filter(gln__in=[st.get("party") for st in d["steps"] if st.get("party")]).values_list("gln", "stage"))
    for st in d["steps"]:
        if st["kind"] == "consumer" or st["state"] == "skipped":   # ohitettu = ei tämän erän reitillä
            continue
        evs = [{"e": e, "d": describe(e), "hidden": False} for e in st["events"]]
        lanes.append({"key": st["key"], "label": st["label"], "icon": st["icon"], "color": st["color"], "events": evs,
                      "state": st["state"], "stage": stage_of_gln.get(st.get("party")) or (st.get("stages") or [""])[0]})
    from chain import engine as chain_engine
    from passport.models import Scan
    scans = Scan.objects.filter(gtin=gtin, lot=lot)
    langs = Counter(scans.values_list("lang", flat=True))
    cities = Counter(scans.values_list("city", flat=True))
    other = [lk2 for lk2 in trace.consumer_lots() if lk2.startswith(gtin + "|")]
    ix = other.index(lk) if lk in other else 0
    return render(request, "epcis/process.html", {
        "title": loc(d["model"].get("name")) or d["model"].get("code") or lot, "d": d, "lanes": lanes, "pips": trace.stage_pips(d),
        "langs": langs.most_common(), "cities": cities.most_common(), "sel_event": request.GET.get("event"),
        "prev": other[ix - 1].split("|")[1] if ix > 0 else None, "next": other[ix + 1].split("|")[1] if ix + 1 < len(other) else None,
        "map": _map(d), "outline": finmap.outline_path(), "dl": f"{settings.PUBLIC_URL}/01/{gtin}/10/{lot}", "dl_text": f"{settings.DISPLAY_URL}/01/{gtin}/10/{lot}",
        "all_lots": [(x.split("|")[1]) for x in other], "masked_any": not sees_all(request.user),   # osallinen näkee koko prosessin, muiden kaupalliset viitteet peitetään
        "shared": trace.shared_lots(d), "packaging": trace.packaging(d), "flow": chain_engine.flow_edges(d["steps"]),
        "recall": stock.recall_of(lk),
    })


@menu_required("process")
@require_POST
def process_delete(request, gtin, lot):
    """Pääkäyttäjä poistaa erän prosessin: kaikki prosessisivun EPCIS-sanomat (sadonkorjuu, pakkaus, lavat, lähetykset,
    vastaanotot, myynti), tunnisteindeksi, erän takaisinveto ja passin skannaukset. Muihin instansseihin jo välitetyt
    kopiot eivät poistu."""
    from passport.models import Scan
    from .models import LotRecall
    if not request.user.is_superuser:
        raise PermissionDenied
    lk = trace.lot_key(gtin, lot)
    if lk not in trace.consumer_lots():
        raise Http404
    d = trace.process(gtin, lot)
    ids = [e.id for e in d["events"]]
    n = Event.objects.filter(id__in=ids).delete()[1].get("epcis.Event", 0)
    LotRecall.objects.filter(lot_key=lk).delete()
    Scan.objects.filter(gtin=gtin, lot=lot).delete()
    log.warning("lot process deleted by %s: %s, %s events", request.user.username, lk, n)
    messages.success(request, _("The process of lot %(l)s was deleted: %(n)s EPCIS events.") % {"l": lot, "n": n})
    return redirect("epcis:processes")


@menu_required("process")
@require_POST
def process_recall(request, gtin, lot):
    """Pääkäyttäjä vetää erän takaisin: syy näkyy marjapassissa varoituksena, eikä erää voi enää kirjata."""
    from .models import LotRecall
    if not request.user.is_superuser:
        raise PermissionDenied
    lk = trace.lot_key(gtin, lot)
    if lk not in trace.consumer_lots():
        raise Http404
    reason = (request.POST.get("reason") or "").strip()[:1000]
    if not reason:
        messages.error(request, _("Give the reason for the recall."))
        return redirect("epcis:process", gtin, lot)
    err = _recall_event(gtin, lot, reason, request.user)
    if err:
        messages.error(request, err)
        return redirect("epcis:process", gtin, lot)
    log.warning("lot recalled by %s: %s: %s", request.user.username, lk, reason)
    messages.warning(request, _("Lot %(l)s was recalled.") % {"l": lot})
    return redirect("epcis:process", gtin, lot)


def _recall_event(gtin, lot, reason, user):
    """Takaisinveto EPCIS-sanomana: ObjectEvent OBSERVE, bizStep holding, disposition recalled, erä quantityListissa ja
    syy kentässä bg:recallReason. Sijainti = tuotteen omistajan (muuten erän ensimmäisen tapahtuman toimijan) GLN.
    Sanoman tallennus luo takaisinvedon (capture._recall_lots), joten sama sanoma toimii myös rajapinnasta."""
    from core.models import TradeItem
    from .capture import store_event
    from .models import CaptureJob
    it = TradeItem.objects.filter(gtin=gtin).select_related("owner").first()
    party = it.owner if it and it.owner_id else None
    if party is None:
        first = next((e for e in reversed(list(trace.process(gtin, lot)["events"])) if e.party_id), None)
        party = first.party if first else None
    if party is None:
        return _("The recall could not be recorded: the lot has no party.")
    loc_uri = gs1.dl_sgln(party.gln)
    now = timezone.localtime()
    ev = {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "holding", "disposition": "recalled",
          "eventTime": now.isoformat(timespec="milliseconds"), "eventTimeZoneOffset": now.strftime("%z")[:3] + ":" + now.strftime("%z")[3:],
          "readPoint": {"id": loc_uri}, "bizLocation": {"id": loc_uri},
          "quantityList": [{"epcClass": gs1.dl_lgtin(gtin, lot)}], "bg:recallReason": reason}
    job = CaptureJob.objects.create(party=party, user=user, via="ui")
    obj, err, _w = store_event(ev, job, "ui", party)
    job.n_events, job.n_failed, job.status = (1, 0, "done") if obj else (0, 1, "failed")
    job.errors = [{"i": 0, "errors": err}] if err else []
    job.save()
    return "; ".join(err) if err else ""


def _coords(lo):
    """Sijainnin karttapiste: oma piste, muuten toimijan piste, muuten toimijan muiden sijaintien keskikohta."""
    if lo is None:
        return None
    if lo.lat is not None and lo.lon is not None:
        return lo.lat, lo.lon
    p = lo.party
    if p.lat is not None and p.lon is not None:
        return p.lat, p.lon
    rest = [(x.lat, x.lon) for x in p.locations.all() if x.lat is not None and x.lon is not None]
    if rest:
        return sum(r[0] for r in rest) / len(rest), sum(r[1] for r in rest) / len(rest)
    return None


def _map(d):
    """Kartan pisteet ja reitti erän omista tapahtumista. Piste = tapahtuman sijainti (readPoint, muuten bizLocation);
    koordinaatit luetaan sijainneista joka kerta, joten jälkikäteen korjattu piste näkyy heti. Viiva = sama lava (SSCC)
    lähetetty yhdestä sijainnista ja vastaanotettu toisessa, sekä peltolohko -> tilan lähetyspaikka. Ei aikapäätelmiä."""
    from .models import EventKey
    pts, by_loc, missing, locs = [], {}, [], {}

    def loc(uri):
        if uri and uri not in locs:
            locs[uri] = Location.by_uri(uri)
        return locs.get(uri)

    def point(e):
        lo = loc(e.read_point) or loc(e.biz_location)
        if lo is None:
            return None
        if lo.pk not in by_loc:
            c = _coords(lo)
            if c is None:
                if lo.label not in missing:
                    missing.append(lo.label)
                by_loc[lo.pk] = None
            else:
                same = next((p for p in pts if (p["lat"], p["lon"]) == c), None)   # sama piste: ei toista merkkiä päälle
                if same is None:
                    same = {"lat": c[0], "lon": c[1], "stage": lo.party.stage, "label": lo.label.split(",")[0]}
                    pts.append(same)
                by_loc[lo.pk] = same
        return by_loc[lo.pk]

    events = list(d["events"])
    at = {e.id: point(e) for e in events}
    sscc = defaultdict(lambda: {"shipping": [], "receiving": []})
    for k in EventKey.objects.filter(event_id__in=[e.id for e in events], kind="sscc", event__biz_step__in=("shipping", "receiving")) \
            .values_list("key", "event_id", "event__biz_step", "event__party_id"):
        sscc[k[0]][k[2]].append((k[1], k[3]))
    pairs = []

    def link(a, b):
        if a and b and a is not b and (id(a), id(b)) not in [(id(x), id(y)) for x, y in pairs]:
            pairs.append((a, b))

    by_party = defaultdict(list)
    for e in events:
        by_party[e.party_id].append(e)
    for e in events:   # peltolohko -> saman toimijan lähetyspaikka
        if e.biz_step == "commissioning" and e.event_type == "ObjectEvent":
            for s in by_party[e.party_id]:
                if s.biz_step == "shipping":
                    link(at[e.id], at[s.id])
    for v in sscc.values():
        # sama lava voi kulkea usean toimijan kautta (terminaali lähettää lavan sellaisenaan): lähettäjä, joka ei ole
        # vastaanottanut lavaa, on alku; vastaanottaja, joka myös lähettää sen, on välipiste; loput ovat määränpäitä
        ship, recv = dict((p_, e_) for e_, p_ in v["shipping"]), dict((p_, e_) for e_, p_ in v["receiving"])
        first = [at.get(e_) for p_, e_ in ship.items() if p_ not in recv]
        mid = [(at.get(recv[p_]), at.get(e_)) for p_, e_ in sorted(ship.items(), key=lambda x: x[1]) if p_ in recv]
        last = [at.get(e_) for p_, e_ in recv.items() if p_ not in ship]
        cur = first
        for m_in, m_out in mid:
            for a in cur:
                link(a, m_in)
            link(m_in, m_out)
            cur = [m_out]
        for a in cur:
            for b in last:
                link(a, b)
    finmap.place(pts)
    routes = [{"x1": a["x"], "y1": a["y"], "x2": b["x"], "y2": b["y"], "stage": a["stage"]} for a, b in pairs]
    return {"points": pts, "routes": routes, "missing": missing, "w": finmap.W, "h": finmap.H}


# ------------------------------------------------------------------ kirjaus (tiedosto / liitä)
SAMPLE_JSON = {
    "@context": ["https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld"],
    "type": "EPCISDocument", "schemaVersion": "2.0", "creationDate": "2026-10-09T08:00:00.000+03:00",
    "epcisBody": {"eventList": [{
        "type": "ObjectEvent", "eventTime": "2026-10-09T07:55:00.000+03:00", "eventTimeZoneOffset": "+03:00",
        "action": "OBSERVE", "bizStep": "inspecting", "disposition": "conformant",
        "readPoint": {"id": "urn:epc:id:sgln:6430100.00001.0"}, "bizLocation": {"id": "urn:epc:id:sgln:6430100.00001.0"},
        "quantityList": [{"epcClass": "urn:epc:class:lgtin:6430100.000103.260820MU", "quantity": 24}],
        "bg:note": "Sample check of a retained pack"}]}}
SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epcis:EPCISDocument xmlns:epcis="urn:epcglobal:epcis:xsd:1" schemaVersion="1.2" creationDate="2026-10-09T08:00:00+03:00">
  <EPCISBody><EventList>
    <ObjectEvent>
      <eventTime>2026-10-09T07:58:00+03:00</eventTime><eventTimeZoneOffset>+03:00</eventTimeZoneOffset>
      <epcList/><action>OBSERVE</action>
      <bizStep>urn:epcglobal:cbv:bizstep:storing</bizStep><disposition>urn:epcglobal:cbv:disp:sellable_not_accessible</disposition>
      <readPoint><id>urn:epc:id:sgln:6430200.00001.52</id></readPoint><bizLocation><id>urn:epc:id:sgln:6430200.00001.0</id></bizLocation>
      <extension><quantityList><quantityElement><epcClass>urn:epc:class:lgtin:6430100.100105.260820HE</epcClass><quantity>40</quantity></quantityElement></quantityList></extension>
    </ObjectEvent>
  </EventList></EPCISBody>
</epcis:EPCISDocument>"""
# Sama tapahtuma EPCIS 2.0 XML -muodossa: oma nimiavaruus, schemaVersion 2.0, quantityList ilman extension-käärettä
SAMPLE_XML2 = """<?xml version="1.0" encoding="UTF-8"?>
<epcis:EPCISDocument xmlns:epcis="urn:epcglobal:epcis:xsd:2" schemaVersion="2.0" creationDate="2026-10-09T08:00:00+03:00">
  <EPCISBody><EventList>
    <ObjectEvent>
      <eventTime>2026-10-09T07:58:00+03:00</eventTime><eventTimeZoneOffset>+03:00</eventTimeZoneOffset>
      <epcList/><action>OBSERVE</action>
      <bizStep>urn:epcglobal:cbv:bizstep:storing</bizStep><disposition>urn:epcglobal:cbv:disp:sellable_not_accessible</disposition>
      <readPoint><id>urn:epc:id:sgln:6430200.00001.52</id></readPoint><bizLocation><id>urn:epc:id:sgln:6430200.00001.0</id></bizLocation>
      <quantityList><quantityElement><epcClass>urn:epc:class:lgtin:6430100.100105.260820HE</epcClass><quantity>40</quantity></quantityElement></quantityList>
    </ObjectEvent>
  </EventList></EPCISBody>
</epcis:EPCISDocument>"""


@menu_required("capture")
def capture_page(request):
    job = None
    act = request.POST.get("act") if request.method == "POST" else None
    if request.method == "POST" and act not in ("build", "send"):
        if request.FILES.get("file") and request.FILES["file"].size > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            messages.error(request, _("The document could not be read: %(e)s") % {"e": "file too large"})
            return redirect("epcis:capture_page")
        raw = request.FILES["file"].read() if request.FILES.get("file") else (request.POST.get("payload") or "").encode()
        try:
            job = capture(raw, via="upload", party=party_of(request.user), user=request.user)
        except CaptureError as e:
            messages.error(request, _("The document could not be read: %(e)s") % {"e": e})
    jobs = CaptureJob.objects.select_related("party", "user")[:15]
    # kirjausesimerkki valitun prosessimallin vaiheelle oikeilla tunnisteilla
    from . import examples
    from .xmlio import document_xml
    models = _models_for(request.user)
    model = next((m for m in models if m.code == request.GET.get("model")), None)
    # käyttäjä kirjaa vain vaiheita, joiden toimija on jokin hänen toimijoistaan; pääkäyttäjä kaikkia
    own_glns = None if request.user.is_superuser else {p.gln for p in parties_of(request.user)}
    steps = []
    for n, st in enumerate(model.steps.all() if model else [], 1):
        st.pos = n   # järjestysnumero mallissa
        if st.kind != "consumer" and (own_glns is None or st.party in own_glns):
            steps.append(st)
    step = next((st for st in steps if st.key == request.GET.get("step")), None)
    # vaiheen lomake: "build" päivittää sanoman annetuilla arvoilla, "send" myös kirjaa sen
    values = {k: v for k, v in request.POST.items() if k not in ("csrfmiddlewaretoken", "act")} if act else None
    ex = examples.step_example(model, step, request.user, values) if step else None
    if act == "send" and ex and ex["doc"]:
        job = capture(ex["doc"], via="upload", party=party_of(request.user), user=request.user)
    own = bool(ex and ex["party"] and (request.user.is_superuser or ex["party"] in parties_of(request.user)))
    ex_json = json.dumps(ex["doc"], indent=2, ensure_ascii=False) if ex and ex["doc"] else ""
    return render(request, "epcis/capture.html", {
        "title": _("Capture events"), "job": job, "jobs": jobs, "sample_json": json.dumps(SAMPLE_JSON, indent=2, ensure_ascii=False),
        "sample_xml": SAMPLE_XML, "sample_xml2": SAMPLE_XML2, "models": models, "model": model, "steps": steps, "step": step, "ex": ex, "ex_own": own,
        "ex_json": ex_json, "ex_json_js": ex_json.replace("<", "\\u003c"),
        "ex_xml": document_xml(ex["doc"]["epcisBody"]["eventList"]) if ex and ex["doc"] else ""})


# ------------------------------------------------------------------ yhteydet
@menu_required("connections")
def connections(request):
    p = party_of(request.user)
    all_ = sees_all(request.user)
    new_key = None
    if request.method == "POST":
        act = request.POST.get("act")
        own = parties_of(request.user)
        target = Party.objects.filter(id=request.POST.get("party")).first() if all_ else \
            next((x for x in own if str(x.id) == request.POST.get("party")), p)
        if act == "key" and target:
            name = (request.POST.get("name") or "API").strip()
            _o, new_key = ApiKey.make(target, "API" if name == peers.KEY_NAME else name)   # nimi on varattu yhteyksille
        elif act == "revoke":
            ApiKey.objects.filter(id=request.POST.get("id"), **({} if all_ else {"party__in": parties_of(request.user)})).update(active=False)
            return redirect("epcis:connections")
        elif act == "peer" and all_ and target and request.POST.get("url") and request.POST.get("token"):
            try:
                peer, note = peers.connect(target, request.POST["url"], request.POST["token"], request.POST.get("our_url"))
            except peers.PeerError as e:
                messages.error(request, str(e))
                return redirect("epcis:connections")
            if peer.last_ok:
                messages.success(request, _("Connected to %(party)s. The other system created the return connection automatically.")
                                 % {"party": peer.party.name})
            else:
                messages.warning(request, _("Connection saved, but the other system did not answer: %(err)s") % {"err": peer.last_error})
            peers.push_all(party=target)
            return redirect("epcis:connections")
        elif act in ("peersync", "peeroff", "peeron", "peerdel") and all_:
            peer = Peer.objects.filter(id=request.POST.get("id")).select_related("party").first()
            if peer and act == "peersync":
                r = peers.push(peer, force_models=True)
                try:
                    peers._call(peer.url, peer.token, "sync", {"format": peers.FORMAT}, timeout=10)
                except peers.PeerError:
                    pass
                if r["ok"]:
                    messages.success(request, _("Synchronised: %(n)s events sent.") % {"n": r["sent"]})
                else:
                    messages.error(request, r["error"])
            elif peer and act in ("peeroff", "peeron"):
                peer.active = act == "peeron"
                peer.save(update_fields=["active"])
            elif peer and act == "peerdel":
                peers.disconnect(peer)
            return redirect("epcis:connections")
        elif act == "sub" and target and request.POST.get("url"):
            problem = peers.url_problem(request.POST["url"])
            if problem:
                messages.error(request, _("The address is not allowed: %(why)s") % {"why": problem})
                return redirect("epcis:connections")
            q = {}
            if request.POST.get("bizstep"):
                q["EQ_bizStep"] = request.POST["bizstep"]
            Subscription.objects.create(party=target, name=request.POST.get("name") or "Webhook", url=request.POST["url"],
                                        fmt=request.POST.get("fmt") or "json", secret=request.POST.get("secret", ""), query=q)
            return redirect("epcis:connections")
        elif act == "subdel":
            Subscription.objects.filter(id=request.POST.get("id"), **({} if all_ else {"party__in": parties_of(request.user)})).delete()
            return redirect("epcis:connections")
    own = parties_of(request.user)
    keys = ApiKey.objects.select_related("party") if all_ else ApiKey.objects.filter(party__in=own)
    subs = Subscription.objects.select_related("party") if all_ else Subscription.objects.filter(party__in=own)
    peer_qs = Peer.objects.select_related("party")
    rows = []
    for pr in peer_qs:
        known = dict(pr.known.values_list("direction").annotate(n=Count("id")))
        rows.append({"p": pr, "out": known.get("out", 0), "in": known.get("in", 0)})
    base = settings.DISPLAY_URL + "/epcis/2.0"
    return render(request, "epcis/connections.html", {
        "title": _("Bluupick interfaces"), "keys": keys, "subs": subs, "new_key": new_key, "base": base,
        "peers": rows, "peer_log": PeerLog.objects.filter(peer__in=peer_qs).select_related("peer__party")[:12],
        "our_url": settings.PUBLIC_URL, "display_url": settings.DISPLAY_URL,
        "deliveries": Delivery.objects.filter(subscription__in=subs).select_related("subscription")[:12],
        "parties": Party.objects.all() if all_ else own, "all": all_,
        "pick": all_ or len(own) > 1,
        "biz_steps": cbv.BIZ_STEPS})


# ------------------------------------------------------------------ EPCIS 2.0 REST
def _api_user(request):
    """Bearer-avain -> (toimija, None) tai kirjautunut käyttäjä -> (toimija, user)."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        k = ApiKey.lookup(auth[7:].strip())
        if k:
            ApiKey.objects.filter(id=k.id).update(last_used=timezone.now())
            return k.party, None, True
        return None, None, False
    if request.user.is_authenticated:
        # Istunto kelpaa rajapintaan vain samoin oikeuksin kuin käyttöliittymässä: luku = EPCIS-monitori,
        # kirjoitus = tapahtumien kirjaus + CSRF-token. API-avain toimii aina oman toimijansa nimissä.
        if request.method in ("GET", "HEAD", "OPTIONS"):
            if not has_menu(request.user, "monitor"):
                return None, None, False
        elif not has_menu(request.user, "capture") or \
                CsrfViewMiddleware(lambda r: None).process_view(request, None, (), {}) is not None:
            return None, None, False
        return party_of(request.user), request.user, True
    return None, None, False


def _problem(status, title, detail="", errors=None):
    body = {"type": f"epcisException:{title}", "title": title, "status": status, "detail": detail}
    if errors:
        body["errors"] = errors
    r = JsonResponse(body, status=status, content_type="application/problem+json")
    for k, v in EPCIS_HEADERS.items():
        r[k] = v
    return r


def _resp(data, status=200, xml=False):
    if xml:
        r = HttpResponse(data, status=status, content_type="application/xml; charset=utf-8")
    else:
        r = JsonResponse(data, status=status, json_dumps_params={"ensure_ascii": False}, content_type="application/ld+json")
    for k, v in EPCIS_HEADERS.items():
        r[k] = v
    return r


@csrf_exempt
def api_root(request):
    if request.method == "OPTIONS":
        return _resp({})
    base = request.build_absolute_uri(reverse("epcis:api_root"))
    return _resp({"name": "Bluupick", "epcisVersion": "2.0.0", "cbvVersion": "2.0.0",
                  "endpoints": {"capture": base + "capture", "events": base + "events", "eventTypes": base + "eventTypes"},
                  "formats": ["application/ld+json", "application/json", "application/xml"],
                  "identifiers": ["GS1 Digital Link URI", "EPC URN"]})


@csrf_exempt
def api_capture(request):
    if request.method == "OPTIONS":
        return _resp({})
    party, user, ok = _api_user(request)
    if not ok:
        return _problem(401, "UnauthorizedRequestException", "Send Authorization: Bearer <API key>")
    if request.method == "GET":
        jobs = CaptureJob.objects.filter(party=party).order_by("-created")[:50] if party else CaptureJob.objects.none()
        return _resp({"captureJobs": [_job_json(request, j) for j in jobs]})
    if request.method != "POST":
        return _problem(405, "MethodNotAllowed")
    try:
        job = capture(request.body, via="api", party=party, user=user, content_type=request.content_type)
    except CaptureError as e:
        return _problem(400, "ValidationException", str(e))
    r = _resp(_job_json(request, job), status=202 if job.status != "failed" else 400)
    r["Location"] = request.build_absolute_uri(reverse("epcis:api_job", args=[job.id]))
    return r


def _job_json(request, j):
    return {"captureID": str(j.id), "createdAt": j.created.isoformat(), "running": False, "success": j.status == "done",
            "captureErrorBehaviour": "proceed", "status": j.status, "eventsCaptured": j.n_events, "eventsFailed": j.n_failed,
            "errors": j.errors, "warnings": j.warnings,
            "href": request.build_absolute_uri(reverse("epcis:api_job", args=[j.id]))}


@csrf_exempt
def api_job(request, pk):
    party, user, ok = _api_user(request)
    if not ok:
        return _problem(401, "UnauthorizedRequestException")
    jobs = CaptureJob.objects.all()
    if not (user is not None and sees_all(user)):
        jobs = jobs.filter(party=party) if party else jobs.none()
    j = jobs.filter(pk=pk).first()
    if not j:
        return _problem(404, "NoSuchResourceException", "capture job not found or not visible")
    return _resp(_job_json(request, j))


def _api_scope(party, user):
    qs = Event.objects.all()
    if user is not None:
        return visible(user, qs)
    if party and party.stage in ("authority",):
        return qs
    from django.db.models import Q
    from .models import EventKey
    own = qs.filter(Q(party=party) | Q(source_gln=party.gln) | Q(dest_gln=party.gln))
    keys = EventKey.objects.filter(event__in=own)
    ids = set(own.values_list("id", flat=True))
    ids |= set(EventKey.objects.filter(key__in=keys.values("key")).values_list("event_id", flat=True))
    return qs.filter(id__in=ids)


@csrf_exempt
def api_events(request):
    if request.method == "OPTIONS":
        return _resp({})
    party, user, ok = _api_user(request)
    if not ok:
        return _problem(401, "UnauthorizedRequestException", "Send Authorization: Bearer <API key>")
    if request.method == "POST":   # yksittäinen tapahtuma (EPCIS 2.0: POST /events)
        try:
            job = capture(request.body, via="api", party=party, user=user)
        except CaptureError as e:
            return _problem(400, "ValidationException", str(e))
        if job.n_events == 0:
            return _problem(400, "ValidationException", "event rejected", job.errors or job.warnings)
        ev = job.events.first()
        r = _resp({"eventID": ev.event_id}, status=201)
        r["Location"] = request.build_absolute_uri(reverse("epcis:api_event", args=[base64.urlsafe_b64encode(ev.event_id.encode()).decode()]))
        return r
    qs, errors = apply_params(_api_scope(party, user), request.GET)
    if errors:
        return _problem(400, "QueryParameterException", "; ".join(errors))
    try:
        per = max(1, min(int(request.GET.get("perPage", 100)), 1000))
        offset = int(base64.urlsafe_b64decode(request.GET.get("nextPageToken", "") + "==").decode() or 0) if request.GET.get("nextPageToken") else 0
        if offset < 0:
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return _problem(400, "QueryParameterException", "perPage or nextPageToken invalid")
    rows = list(qs.order_by("event_time", "id")[offset:offset + per + 1])
    more = len(rows) > per
    events = [e.doc for e in rows[:per]]
    xml = "xml" in request.headers.get("Accept", "") or request.GET.get("format") == "xml"
    if xml:
        r = _resp(document_xml(events, query=True), xml=True)
    else:
        doc = document(events)
        doc["type"] = "EPCISQueryDocument"
        doc["epcisBody"] = {"queryResults": {"queryName": "SimpleEventQuery", "resultsBody": {"eventList": events}}}
        r = _resp(doc)
    if more:
        tok = base64.urlsafe_b64encode(str(offset + per).encode()).decode().rstrip("=")
        q = request.GET.copy()
        q["nextPageToken"] = tok
        r["Link"] = f'<{request.build_absolute_uri(request.path)}?{q.urlencode()}>; rel="next"'
    return r


@csrf_exempt
def api_event(request, eid):
    party, user, ok = _api_user(request)
    if not ok:
        return _problem(401, "UnauthorizedRequestException")
    try:
        event_id = base64.urlsafe_b64decode(eid + "==").decode()
    except (ValueError, UnicodeDecodeError):
        event_id = eid
    e = _api_scope(party, user).filter(event_id=event_id).first()
    if not e:
        return _problem(404, "NoSuchResourceException", "event not found or not visible")
    if "xml" in request.headers.get("Accept", ""):
        return _resp(document_xml([e.doc]), xml=True)
    return _resp(document([e.doc]))


def api_vocab(request, kind):
    vocab = {"eventTypes": cbv.EVENT_TYPES, "bizSteps": cbv.BIZ_STEPS, "dispositions": cbv.DISPOSITIONS}.get(kind)
    if vocab is None:
        raise Http404
    return _resp({"@set": list(vocab)})


@menu_required("monitor")
def event_json(request, pk):
    e = get_object_or_404(visible(request.user), pk=pk)
    fmt = request.GET.get("fmt", "json")
    doc = mask(e, request.user)
    if fmt == "xml":
        return HttpResponse(document_xml([doc]), content_type="application/xml; charset=utf-8")
    return JsonResponse(document([doc]), json_dumps_params={"ensure_ascii": False, "indent": 2})


# ------------------------------------------------------------------ Bluupick-yhteydet (järjestelmästä toiseen)
def _peer_sender(request):
    """Vain toimijan token kelpaa: toinen järjestelmä esiintyy aina oman toimijansa nimissä."""
    auth = request.headers.get("Authorization", "")
    k = ApiKey.lookup(auth[7:].strip()) if auth.startswith("Bearer ") else None
    if k and k.name != peers.KEY_NAME:   # tavallinen API-avain ei kelpaa: yhteyden vastaanotto ohittaa toimijarajauksen
        return None
    if k:
        ApiKey.objects.filter(id=k.id).update(last_used=timezone.now())
    return k.party if k else None


def _peer_json(request):
    try:
        return json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


@csrf_exempt
@require_POST
def peer_hello(request):
    sender, data = _peer_sender(request), _peer_json(request)
    if not sender:
        return _problem(401, "UnauthorizedRequestException", "Send Authorization: Bearer <token>")
    try:
        peer = peers.hello(sender, data or {})
    except peers.PeerError as e:
        return _problem(400, "ValidationException", str(e))
    peers.push_all(party=sender)
    return _resp({"ok": True, "you": {"gln": sender.gln, "name": sender.name}, "peer": peer.id})


@csrf_exempt
@require_POST
def peer_inbox(request):
    sender, data = _peer_sender(request), _peer_json(request)
    if not sender:
        return _problem(401, "UnauthorizedRequestException", "Send Authorization: Bearer <token>")
    if data is None:
        return _problem(400, "ValidationException", "invalid JSON")
    try:
        return _resp(peers.receive(sender, data), status=202)
    except peers.PeerError as e:
        return _problem(400, "ValidationException", str(e))
    except CaptureError as e:
        return _problem(400, "ValidationException", str(e))


@csrf_exempt
@require_POST
def peer_sync(request):
    sender = _peer_sender(request)
    if not sender:
        return _problem(401, "UnauthorizedRequestException", "Send Authorization: Bearer <token>")
    peers.push_all(party=sender)
    return _resp({"ok": True}, status=202)

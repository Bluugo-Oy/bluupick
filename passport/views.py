# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Marjapassi ja GS1 Digital Link -resolveri.

Pakkauksen 2D-koodi sisältää GS1 Digital Link -URI:n https://<palvelu>/01/<GTIN>/10/<erä>.
Resolveri avaa kuluttajalle kansantajuisen marjapassin, joka rakennetaan EPCIS-tapahtumista.
Kuluttajalle näytetään vain julkiset tiedot: ei ostotilauksia, hintoja tai määriä kaupoittain.
"""
from __future__ import annotations

import io

from django.conf import settings
from django.contrib import messages
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin

from core import gs1
from core.access import client_ip, has_menu, menu_required, sees_all
from core.i18n import LANGS
from core.models import Location, TradeItem
from chain import engine as chain_engine
from epcis import trace

from .models import SECTIONS, Passport, Scan

SECTION_LABELS = {
    "origin": ("fa-seedling", "Origin"), "journey": ("fa-route", "Journey"), "map": ("fa-map-location-dot", "Map"),
    "freshness": ("fa-calendar-check", "Freshness"), "quality": ("fa-star-half-stroke", "Quality"),
    "producer": ("fa-tractor", "Producer"), "verify": ("fa-shield-halved", "Verification"), "recipe": ("fa-lightbulb", "Tips"),
}


def _section_labels():
    return {"origin": _("Origin"), "journey": _("Journey"), "map": _("Map"), "freshness": _("Freshness"),
            "quality": _("Quality"), "producer": _("Producer"), "verify": _("Verification"), "recipe": _("Tips")}


def consumer_context(gtin: str, lot: str | None):
    g = gs1.gtin14(gtin)
    item = TradeItem.objects.filter(gtin=g).select_related("contains").first()
    if not item:
        raise Http404
    if item.level == "case":
        item = item.consumer_item
        g = item.gtin
    if item.level != "consumer":   # marjapassi vain kuluttajapakkauksille
        raise Http404
    pp = Passport.objects.filter(item=item).first()
    if not lot:
        lots = [lk for lk in trace.consumer_lots() if lk.startswith(g + "|")]
        lot = lots[-1].split("|")[1] if lots else None
    d = trace.process(g, lot) if lot and trace.lot_key(g, lot) in trace.consumer_lots() else None
    from epcis.stock import recall_of
    ctx = {"item": item, "pp": pp, "lot": lot, "d": d, "sections": pp.sections if pp else SECTIONS,
           "recall": recall_of(trace.lot_key(g, lot)) if lot else None,
           "dl": f"{settings.PUBLIC_URL}/01/{g}/10/{lot}" if lot else f"{settings.PUBLIC_URL}/01/{g}"}
    if not d:
        return ctx
    h0 = d["harvests"][0] if d["harvests"] else None
    farm = h0["party"] if h0 else None
    field_loc = None
    if h0:
        field_loc = Location.by_uri(h0["event"].read_point)
    pack_ev = d["transforms"][0] if d["transforms"] else None
    temps = [e.summary.get("temp_max") for e in d["events"] if e.has_sensor and e.stage != "retail"]
    temps_min = [e.summary.get("temp_min") for e in d["events"] if e.has_sensor and e.stage != "retail"]
    insp = inspection_of(d)
    dc_ev = next((e for e in d["events"] if e.stage == "wholesale" and e.biz_step == "receiving"), None)
    first_store = min((s for s in d["stores"] if s.get("first")), key=lambda s: s["first"], default=None)
    ctx.update({
        "farm": farm, "h0": h0, "field": field_loc, "pack_ev": pack_ev, "insp": insp,
        "temp_range": (min(temps_min), max(temps)) if temps else None, "dc_ev": dc_ev, "first_store": first_store,
        "harvest_date": h0["ilmd"].get("cbvmda:harvestStartDate") if h0 else None,
        "variety": h0["ilmd"].get("bg:variety") if h0 else None,
        "pickers": sum(trace.as_int(h["ilmd"].get("bg:pickers")) for h in d["harvests"]),
        "verified": d["status"] == "ok", "map": _mini_map(d),
        "checks_public": [c for c in d["checks"] if c.get("public", True)],
        "journey": chain_engine.journey(d),
        "wild": bool(h0 and h0["ilmd"].get("bg:cultivation") == "wild"),
    })
    return ctx


def inspection_of(d):
    """Passin laatutarkastus: vain tätä erää (tai sen raaka-aine-eriä) tai vain tämän erän lavaa koskeva tapahtuma;
    sekalavan tarkastus voi koskea muita tuotteita, eikä sen arvoja näytetä tämän tuotteen passissa."""
    mine = {trace.lot_key(d["gtin"], d["lot"])} | {h["lot_key"] for h in d["harvests"]}
    own_pallets = {c["sscc"] for c in d["containers"] if not c["mixed"]}
    return next((e for e in d["events"] if e.biz_step == "inspecting"
                 and any(k.lot_key in mine or (k.kind == "sscc" and k.key in own_pallets) for k in e.keys.all())), None)


def _mini_map(d):
    from core import finmap
    from epcis.views import _map
    m = _map(d)
    m["outline"] = finmap.outline_path()
    return m


def _count_scan(request, gtin, lot) -> bool:
    """Sama erä samasta selaimesta lasketaan kerran BEPCIS_SCAN_RATE_SECONDS-aikana (ei henkilötietoja: IP:stä
    ja selaimesta vain lyhyt tiiviste välimuistiin). Botit ja toistot eivät kasvata kantaa rajatta."""
    import hashlib
    from django.core.cache import cache
    who = hashlib.sha256(f"{client_ip(request)}|{request.headers.get('User-Agent', '')}".encode()).hexdigest()[:24]
    key = f"bepcis-scan-{gtin}-{lot}-{who}"
    if cache.get(key):
        return False
    cache.set(key, 1, settings.SCAN_RATE_SECONDS)
    return True


def resolve(request, gtin, lot=None):
    """GS1 Digital Link -resolveri: /01/{gtin}/10/{lot}. Kirjaa skannauksen ilman henkilötietoja."""
    lang = request.GET.get("lang")
    if not lang:
        al = request.headers.get("Accept-Language", "fi")[:2]
        lang = al if al in LANGS else "fi"
    translation.activate(lang)
    ctx = consumer_context(gtin, lot)
    pp = ctx.get("pp")
    if pp is not None and not pp.published and not (request.user.is_authenticated and has_menu(request.user, "passports")):
        raise Http404   # julkaisematonta passia ei näytetä kuluttajille
    if not request.GET.get("preview") and ctx.get("d") and _count_scan(request, ctx["item"].gtin, ctx["lot"]):
        Scan.objects.create(created=timezone.now(), gtin=ctx["item"].gtin, lot=ctx["lot"], lang=lang, source="web")
    ctx["lang"] = lang
    ctx["langs"] = LANGS
    ctx["preview"] = bool(request.GET.get("preview"))
    resp = render(request, "passport/consumer.html", ctx)
    resp["Content-Language"] = lang
    return resp


@xframe_options_sameorigin
def consumer_preview(request, gtin, lot):
    return resolve(request, gtin, lot)


def qr(request, gtin, lot):
    """GS1 Digital Link -QR-koodi SVG-muodossa."""
    import qrcode
    import qrcode.image.svg
    url = f"{settings.PUBLIC_URL}/01/{gs1.gtin14(gtin)}/10/{lot}"
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return HttpResponse(buf.getvalue(), content_type="image/svg+xml")


def _consumer_items(user):
    """Kuluttajapakkaukset, joiden passeja käyttäjä näkee: pääkäyttäjä kaikki, muut omien prosessiensa tuotteet."""
    from epcis.views import _model_gtins
    qs = TradeItem.objects.filter(level="consumer")
    return qs if sees_all(user) else qs.filter(gtin__in=_model_gtins(user))


@menu_required("passports")
def passport_list(request):
    """Marjapassit riveinä: yksi rivi per kuluttajaerä (erän kaikilla pakkauksilla on sama erätasoinen Digital Link).
    Passeja voi olla satoja, joten haku, suodattimet ja sivutus."""
    from django.core.paginator import Paginator
    items = {it.gtin: it for it in _consumer_items(request.user)}
    q = (request.GET.get("q") or "").strip().lower()
    item_f = request.GET.get("item", "")
    status_f = request.GET.get("status", "")
    lots = [trace.split_key(lk) for lk in reversed(trace.consumer_lots()) if trace.split_key(lk)[0] in items]
    lots = [(g, lot) for g, lot in lots if (not item_f or g == item_f) and (not q or q in lot.lower() or q in items[g].label.lower())]
    rows = []
    for g, lot in lots:
        if status_f:
            d = trace.process(g, lot)
            if d["status"] != status_f:
                continue
        rows.append((g, lot))
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    scans = dict(Scan.objects.filter(gtin__in=items).values_list("lot").annotate(n=Count("id")))
    out = []
    for g, lot in page:
        d = trace.process(g, lot)
        real = [s for s in d["steps"] if s["kind"] != "consumer" and s["key"] != "_other"]
        out.append({"item": items[g], "lot": lot, "d": d, "scans": scans.get(lot, 0),
                    "done": sum(1 for s in real if s["events"]), "total": len(real),
                    "dl": f"{settings.DISPLAY_URL}/01/{g}/10/{lot}"})
    from epcis.stock import recalled_keys
    rec = recalled_keys()
    for r in out:
        r["recalled"] = trace.lot_key(r["item"].gtin, r["lot"]) in rec
    page.object_list = out
    qd = request.GET.copy()
    qd.pop("page", None)
    passports = {p.item_id: p for p in Passport.objects.filter(item__in=items.values())}
    return render(request, "passport/list.html", {
        "title": _("Berry passports"), "page": page, "qs": qd.urlencode(), "f": request.GET, "total": len(rows),
        "items": [{"item": it, "pp": passports.get(it.id)} for it in items.values()]})


@menu_required("passports")
def passport_detail(request, gtin, lot=None):
    from epcis.stock import recall_of
    item = get_object_or_404(_consumer_items(request.user), gtin=gs1.gtin14(gtin))   # vain kuluttajapakkaukset
    pp, _c = Passport.objects.get_or_create(item=item, defaults={"sections": list(SECTIONS)})
    if request.method == "POST" and has_menu(request.user, "products"):
        pp.sections = [s for s in SECTIONS if request.POST.get(f"s_{s}")]
        pp.published = bool(request.POST.get("published"))
        for lg in LANGS:
            if request.POST.get(f"story_{lg}") is not None:
                pp.story[lg] = request.POST.get(f"story_{lg}", "").strip()
        pp.save()
        messages.success(request, _("Berry passport saved."))
        return redirect(request.path)
    lots = [lk.split("|")[1] for lk in trace.consumer_lots() if lk.startswith(item.gtin + "|")][::-1]
    lot = lot or (lots[0] if lots else None)
    d = trace.process(item.gtin, lot) if lot else None
    return render(request, "passport/detail.html", {
        "title": item.label, "item": item, "pp": pp, "lot": lot, "lots": lots, "d": d,
        "dl": f"{settings.PUBLIC_URL}/01/{item.gtin}/10/{lot}", "dl_text": f"{settings.DISPLAY_URL}/01/{item.gtin}/10/{lot}", "sections": SECTIONS, "labels": _section_labels(),
        "icons": {k: v[0] for k, v in SECTION_LABELS.items()}, "langs": LANGS,
        "can_edit": has_menu(request.user, "products"),
        "recall": recall_of(trace.lot_key(item.gtin, lot)) if lot else None,
        "scans": Scan.objects.filter(gtin=item.gtin, lot=lot).count() if lot else 0})

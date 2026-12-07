# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Perustietojen ylläpito: toimijat, sijainnit ja tuotteet.

Toimijalla, sijainnilla ja tuotteella on kaksi tilaa: aktiivinen ja ei aktiivinen. Jos niillä on jo jäljitysdataa
(EPCIS-tapahtumia, kuluttajaskannauksia, sovittuja prosesseja), niitä ei voi poistaa, vaan ne merkitään
ei aktiivisiksi: historia säilyy, mutta niitä ei enää tarjota uusiin kirjauksiin. Samasta syystä
toimijan GLN, sijainnin GLN + laajennus ja tuotteen GTIN lukitaan, kun dataa on, koska tunniste kytkee sanomat niihin.
"""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import cbv, geo, gs1
from .access import has_menu, menu_required, parties_of
from .i18n import LANGS
from .models import STAGE_CHOICES, Location, Party, TradeItem



def _next(request, default):
    """Paluuosoite vain tähän palvelimeen (ei avointa uudelleenohjausta)."""
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


# ------------------------------------------------------------------ oikeudet
def can_manage_parties(user) -> bool:
    return user.is_superuser or user.has_perm("core.change_party")


def product_admin(user) -> bool:
    """Pääkäyttäjä näkee ja muuttaa kaikkia tuotteita."""
    return user.is_superuser or user.has_perm("core.change_tradeitem")


def visible_products(user):
    """Tuotteet, jotka käyttäjä näkee: pääkäyttäjä ja kaiken näkevä rooli (esim. valvoja) kaikki,
    muut vain omien toimijoidensa tuotteet. Muokata saa vain pääkäyttäjä tai tuotteen omistajan käyttäjä."""
    from .access import sees_all
    return TradeItem.objects.all() if product_admin(user) or sees_all(user) else TradeItem.objects.filter(owner__in=parties_of(user))


def container_choices(user, item: TradeItem | None = None):
    """Mitä tuote voi sisältää: omat tuotteet sekä niiden prosessien tuotteet, joissa käyttäjän toimija on osallisena
    (esim. pakkaamo pakkaa tuottajan irtomarjan omaan rasiaansa). Pääkäyttäjälle kaikki."""
    qs = TradeItem.objects.filter(level__in=["bulk", "consumer"]).select_related("owner")
    if item is not None and item.pk:
        qs = qs.exclude(pk=item.pk)
    if product_admin(user):
        return qs
    from chain.models import ProcessModel
    ps = parties_of(user)
    glns = {p.gln for p in ps}
    in_models = {it.pk for m in ProcessModel.objects.filter(status="active").prefetch_related("items")
                 if glns & set(m.participants or []) for it in m.items.all()}
    keep = {item.contains_id} if item is not None and item.contains_id else set()   # nykyinen valinta säilyy
    from django.db.models import Q
    return qs.filter(Q(owner__in=ps) | Q(pk__in=in_models | keep))


def can_manage_product(user, item: TradeItem | None = None) -> bool:
    """Pääkäyttäjä hallitsee kaikkia tuotteita; muut vain omien toimijoidensa tuotteita (tuotevalikon oikeudella)."""
    if product_admin(user):
        return True
    ps = parties_of(user)
    return bool(ps and has_menu(user, "products") and (item is None or item.owner_id in {p.id for p in ps}))


def _lang_values(post, field) -> dict:
    return {lg: (post.get(f"{field}_{lg}") or "").strip() for lg in LANGS if (post.get(f"{field}_{lg}") or "").strip()}


def _float(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _int(v, default=0):
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------ toimijat
@menu_required("parties")
def party_edit(request, pk=None):
    if not can_manage_parties(request.user):
        raise PermissionDenied
    p = get_object_or_404(Party, pk=pk) if pk else Party(stage="producer")
    usage = p.usage() if p.pk else {"events": 0, "items": 0}
    locked = bool(usage["events"])
    old_gln = p.gln if p.pk else ""
    errors = {}
    if request.method == "POST":
        d = request.POST
        name = (d.get("name") or "").strip()
        gln = (d.get("gln") or "").strip() if not locked else p.gln
        if not name:
            errors["name"] = _("Name is required.")
        if not locked:
            if not (gln.isdigit() and len(gln) == 13 and gs1.valid(gln, 13)):
                errors["gln"] = _("GLN must be 13 digits with a valid check digit.")
            elif Party.objects.filter(gln=gln).exclude(pk=p.pk).exists():
                errors["gln"] = _("Another party already has this GLN.")
        gcp = (d.get("gcp") or "").strip()
        if gcp and not (gcp.isdigit() and 6 <= len(gcp) <= 12):
            errors["gcp"] = _("The GS1 company prefix is 6–12 digits.")
        stage = d.get("stage") if d.get("stage") in dict(STAGE_CHOICES) else p.stage
        # kentät olioon ennen tarkistusta, jotta virheen jälkeen lomake näyttää syötetyt arvot
        p.name, p.gln, p.gcp, p.stage = name, gln, gcp if not locked else (p.gcp or gcp), stage
        p.city, p.region = (d.get("city") or "").strip(), (d.get("region") or "").strip()
        p.lat, p.lon = _float(d.get("lat")), _float(d.get("lon"))
        p.business_id = (d.get("business_id") or "").strip()[:12]
        p.certifications = [c.strip() for c in (d.get("certifications") or "").split(",") if c.strip()]
        p.description = _lang_values(d, "description")
        p.color = d.get("color") or p.color
        p.public = bool(d.get("public"))
        p.active = bool(d.get("active")) if p.pk else True
        if not errors:
            new = not p.pk
            p.save()
            if old_gln and old_gln != p.gln:
                rename_gln(p, old_gln)
            if new and d.get("location_kind") in dict(Location.KINDS):
                Location.objects.get_or_create(gln=p.gln, ext="", defaults={
                    "party": p, "kind": d["location_kind"], "lat": p.lat, "lon": p.lon,
                    "name": {lg: p.name + (f", {p.city}" if p.city else "") for lg in LANGS}})
            messages.success(request, _("Party saved."))
            return redirect("core:parties")
    return render(request, "core/party_form.html", {
        "title": p.name if p.pk else _("New party"), "p": p, "usage": usage, "locked": locked, "errors": errors,
        "stages": [(k, cbv.STAGE_INFO.get(k, {}).get("label", k)) for k, _v in STAGE_CHOICES], "langs": LANGS,
        "kinds": Location.KINDS})


def rename_gln(p: Party, old: str) -> dict:
    """Toimijan GLN vaihtui: GLN:ään arvona viittaavat tiedot seuraavat toimijaa, jotta prosessimalli ja kuvat näyttävät
    aina toimijan nykyisen tunnisteen. Toimijan sijainnit, joilla oli toimijan GLN, prosessimallien vaiheet ja osalliset.
    Tapahtumia toimijalla ei tässä tilanteessa ole (GLN on lukittu, kun tapahtumia on)."""
    from chain.models import ProcessModel, Step
    n_loc = Location.objects.filter(party=p, gln=old).update(gln=p.gln)
    n_step = Step.objects.filter(party=old).update(party=p.gln)
    n_model = 0
    for m in ProcessModel.objects.all():
        parts = list(m.participants or [])
        if old in parts or n_step and m.steps.filter(party=p.gln).exists():
            m.participants = [p.gln if g == old else g for g in parts]
            m.save()   # myös updated-leima -> prosessien välimuisti uusiutuu
            n_model += 1
    return {"locations": n_loc, "steps": n_step, "models": n_model}


@menu_required("parties")
@require_POST
def party_state(request, pk):
    if not can_manage_parties(request.user):
        raise PermissionDenied
    p = get_object_or_404(Party, pk=pk)
    p.active = not p.active
    p.save()
    messages.success(request, (_("%(n)s is active.") if p.active else _("%(n)s is marked inactive.")) % {"n": p.name})
    return redirect(_next(request, "core:parties"))


@menu_required("parties")
@require_POST
def party_delete(request, pk):
    if not can_manage_parties(request.user):
        raise PermissionDenied
    p = get_object_or_404(Party, pk=pk)
    if not p.deletable:
        messages.error(request, _("%(n)s has traceability data or products and cannot be deleted. Mark it inactive instead.") % {"n": p.name})
        return redirect("core:party_edit", p.pk)
    from chain.models import ProcessModel
    for m in ProcessModel.objects.all():   # poistettu toimija poistuu prosesseista
        if p.gln in (m.participants or []):
            m.participants = [g for g in m.participants if g != p.gln]
            m.save()
    name = p.name
    p.delete()
    messages.success(request, _("%(n)s deleted.") % {"n": name})
    return redirect("core:parties")


# ------------------------------------------------------------------ sijainnit
@menu_required("parties")
def location_edit(request, pk=None):
    """Sijainti kuuluu aina yhdelle toimijalle; toimijalla voi olla monta sijaintia (esim. peltolohkot),
    joista jokaisella oma GLN tai toimijan GLN + laajennus (AI 254)."""
    if not can_manage_parties(request.user):
        raise PermissionDenied
    lo = get_object_or_404(Location.objects.select_related("party"), pk=pk) if pk else None
    if lo is None:
        party = Party.objects.filter(pk=request.GET.get("party") or 0).first()
        lo = Location(party=party, gln="", kind="field")
    usage = lo.usage() if lo.pk else {"events": 0, "users": 0}
    locked = bool(usage["events"])
    errors = {}
    parties = Party.objects.filter(active=True) | Party.objects.filter(pk=lo.party_id or 0)
    if request.method == "POST":
        d = request.POST
        party = parties.filter(pk=d.get("party")).first() if not locked else lo.party
        gln = (d.get("gln") or "").strip() if not locked else lo.gln
        ext = (d.get("ext") or "").strip()[:20] if not locked else lo.ext
        name = _lang_values(d, "name")
        if not party:
            errors["party"] = _("Choose the party.")
        if not name:
            errors["name"] = _("Name is required.")
        if not locked:
            if not gln and party:
                gln = party.gln
            if not (gln.isdigit() and len(gln) == 13 and gs1.valid(gln, 13)):
                errors["gln"] = _("GLN must be 13 digits with a valid check digit.")
            elif Location.objects.filter(gln=gln, ext=ext).exclude(pk=lo.pk).exists():
                errors["gln"] = _("Another location already has this GLN and extension.")
        lo.party, lo.gln, lo.ext, lo.name = party, gln, ext, name
        lo.kind = d.get("kind") if d.get("kind") in dict(Location.KINDS) else lo.kind
        lo.lat, lo.lon = _float(d.get("lat")), _float(d.get("lon"))
        area_text = d.get("area") or ""
        try:
            lo.area = geo.parse_area(area_text)
        except geo.AreaError as e:
            errors["area"] = str(e)
        if lo.area and (lo.lat is None or lo.lon is None):   # karttapiste alueen keskeltä
            lo.lat, lo.lon = geo.centroid(lo.area)
        lo.active = bool(d.get("active")) if lo.pk else True
        if not errors:
            lo.save()
            messages.success(request, _("Location saved."))
            return redirect(_next(request, f"{reverse('core:parties')}?tab=locations"))
    else:
        area_text = geo.to_text(lo.area)
    return render(request, "core/location_form.html", {
        "title": lo.label if lo.pk else _("New location"), "lo": lo, "usage": usage, "locked": locked, "errors": errors,
        "langs": LANGS, "parties": parties.order_by("name").distinct(), "kinds": Location.KINDS, "area_text": area_text,
        "map": {"tiles": settings.MAP_TILES, "attribution": settings.MAP_ATTRIBUTION,
                "parties": {p.id: [p.lat, p.lon] for p in parties if p.lat is not None and p.lon is not None},
                "t": {"corners": _("corners"), "none": _("No area"), "invalid": _("The text is not a valid area yet.")}}})


@menu_required("parties")
@require_POST
def location_state(request, pk):
    if not can_manage_parties(request.user):
        raise PermissionDenied
    lo = get_object_or_404(Location, pk=pk)
    lo.active = not lo.active
    lo.save()
    messages.success(request, (_("%(n)s is active.") if lo.active else _("%(n)s is marked inactive.")) % {"n": lo.label})
    return redirect(_next(request, f"{reverse('core:parties')}?tab=locations"))


@menu_required("parties")
@require_POST
def location_delete(request, pk):
    if not can_manage_parties(request.user):
        raise PermissionDenied
    lo = get_object_or_404(Location, pk=pk)
    if not lo.deletable:
        messages.error(request, _("%(n)s has traceability data or users and cannot be deleted. Mark it inactive instead.") % {"n": lo.label})
        return redirect("core:location_edit", lo.pk)
    name = lo.label
    lo.delete()
    messages.success(request, _("%(n)s deleted.") % {"n": name})
    return redirect(f"{reverse('core:parties')}?tab=locations")


# ------------------------------------------------------------------ tuotteet
@menu_required("products")
def product_edit(request, pk=None):
    it = get_object_or_404(TradeItem, pk=pk) if pk else None
    if not can_manage_product(request.user, it):
        raise PermissionDenied
    admin = product_admin(request.user)
    own = parties_of(request.user)
    if it is None:
        it = TradeItem(level="consumer", owner=own[0] if own else None, berry="", temp_class="unknown")
    usage = it.usage() if it.pk else {"events": 0, "scans": 0, "parents": 0}
    locked = bool(usage["events"] or usage["scans"])
    errors = {}
    # tuotteen voi luoda vain käyttäjän omille toimijoille (pääkäyttäjä kaikille)
    owners = Party.objects.filter(active=True) if admin else Party.objects.filter(pk__in=[p.pk for p in own], active=True)
    if it.pk:   # nykyinen omistaja säilyy valittavana, vaikka se olisi ei aktiivinen
        owners = Party.objects.filter(pk__in=list(owners.values_list("pk", flat=True)) + [it.owner_id])
    containers = container_choices(request.user, it)
    if request.method == "POST":
        d = request.POST
        gtin = gs1.gtin14((d.get("gtin") or "").strip()) if not locked else it.gtin
        name = _lang_values(d, "name")
        if not name:
            errors["name"] = _("Name is required.")
        if not locked:
            if not (gtin.isdigit() and len(gtin) == 14 and gs1.valid(gtin, 14)):
                errors["gtin"] = _("GTIN must be 8, 12, 13 or 14 digits with a valid check digit.")
            elif TradeItem.objects.filter(gtin=gtin).exclude(pk=it.pk).exists():
                errors["gtin"] = _("Another product already has this GTIN.")
        # toimija voi omistaa vain omat tuotteensa; ylläpitäjä valitsee omistajan
        owner = owners.filter(pk=d.get("owner")).first() or (owners.first() if not admin else None) or (it.owner if it.pk else None)
        if not owner:
            errors["owner"] = _("Choose the brand owner.")
        level = d.get("level") if d.get("level") in dict(TradeItem.LEVELS) else it.level
        contains = containers.filter(pk=d.get("contains")).first() if d.get("contains") else None
        it.gtin, it.owner, it.name, it.level, it.contains = gtin, owner, name, level, contains
        it.brand = (d.get("brand") or "").strip()[:60]
        it.berry = (d.get("berry") or "").strip()[:60]   # tuoteryhmä vapaana tekstinä
        it.contains_qty = _int(d.get("contains_qty")) if contains else 0
        it.net_g = _int(d.get("net_g"))
        it.temp_class = d.get("temp_class") if d.get("temp_class") in ("fresh", "frozen", "unknown") else "unknown"
        it.shelf_days = _int(d.get("shelf_days"), 5) or 5
        it.description = _lang_values(d, "description")
        it.color = d.get("color") or it.color
        cert = (d.get("certification") or "").strip()
        it.attrs = {**(it.attrs or {}), "certification": cert} if cert else {k: v for k, v in (it.attrs or {}).items() if k != "certification"}
        it.active = bool(d.get("active")) if it.pk else True
        if not errors:
            it.save()
            messages.success(request, _("Product saved."))
            return redirect("core:products")
    return render(request, "core/product_form.html", {
        "title": it.label if it.pk else _("New product"), "it": it, "usage": usage, "locked": locked, "errors": errors,
        "langs": LANGS, "owners": owners, "levels": TradeItem.LEVELS, "admin": admin,
        "containers": containers})


@menu_required("products")
@require_POST
def product_state(request, pk):
    it = get_object_or_404(TradeItem, pk=pk)
    if not can_manage_product(request.user, it):
        raise PermissionDenied
    it.active = not it.active
    it.save()
    messages.success(request, (_("%(n)s is active.") if it.active else _("%(n)s is marked inactive.")) % {"n": it.label})
    return redirect(_next(request, "core:products"))


@menu_required("products")
@require_POST
def product_delete(request, pk):
    it = get_object_or_404(TradeItem, pk=pk)
    if not can_manage_product(request.user, it):
        raise PermissionDenied
    if not it.deletable:
        messages.error(request, _("%(n)s has traceability data and cannot be deleted. Mark it inactive instead.") % {"n": it.label})
        return redirect("core:product_edit", it.pk)
    name = it.label
    it.delete()
    messages.success(request, _("%(n)s deleted.") % {"n": name})
    return redirect("core:products")

# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import html

from django.contrib import messages
from django.conf import settings
from django.contrib.auth import views as auth_views
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.auth.models import Permission, User
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from epcis.models import Event, EventKey

from . import cbv
from .access import client_ip, locations_of, menu_keys, menu_required, parties_of, sees_all
from .menu import ITEMS, SECTIONS
from .models import Location, Party, Profile, Role, TradeItem


class Login(auth_views.LoginView):
    template_name = "core/login.html"
    redirect_authenticated_user = True

    def _fail_key(self):
        name = (self.request.POST.get("username") or "").strip().lower()[:150]
        return f"bepcis-login-{client_ip(self.request)}-{name}"

    def post(self, request, *a, **kw):
        # Django ei jarruta kirjautumisyrityksiä: tunnus + IP lukitaan hetkeksi liian monen virheen jälkeen.
        if cache.get(self._fail_key(), 0) >= settings.LOGIN_MAX_FAILURES:
            return self.render_to_response(self.get_context_data(form=self.form_class(request), locked=True))
        return super().post(request, *a, **kw)

    def form_invalid(self, form):
        key = self._fail_key()
        cache.set(key, cache.get(key, 0) + 1, 15 * 60)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._fail_key())
        return super().form_valid(form)


@require_POST
def theme(request):
    if request.user.is_authenticated:
        prof, _c = Profile.objects.get_or_create(user=request.user)
        prof.theme = "light" if prof.theme == "dark" else "dark"
        prof.save(update_fields=["theme"])
        return JsonResponse({"theme": prof.theme})
    return JsonResponse({"theme": "dark"})


def home(request):
    if not request.user.is_authenticated:
        return redirect("core:login")
    keys = menu_keys(request.user)
    for key in ITEMS:
        if key in keys:
            return redirect(ITEMS[key][2])
    # ei yhtään valikkoa: rooli on merkitty ei aktiiviseksi tai sille ei ole annettu valikkoja
    return render(request, "core/no_access.html", {"title": _("No access")}, status=403)


def _page(request, rows, per=50):
    """Taulukkosivutus: sivu + suodattimet ilman page-parametria sivulinkkejä varten."""
    q = request.GET.copy()
    q.pop("page", None)
    return Paginator(rows, per).get_page(request.GET.get("page")), q.urlencode()


def _hit(q, *texts):
    return not q or any(q in (t or "").lower() for t in texts)


@menu_required("parties")
def parties(request):
    """Toimijat ja sijainnit taulukkoina sekä sijainnit kartalla; rivistä hypätään EPCIS-monitoriin rivin tunnisteella suodatettuna."""
    tab = request.GET.get("tab") if request.GET.get("tab") in ("locations", "map") else "parties"
    q = request.GET.get("q", "").strip().lower()
    stage_f = request.GET.get("stage", "")
    from .masterdata import can_manage_parties
    # käyttäjä näkee vain omat toimijansa ja sijaintinsa; pääkäyttäjä ja kaiken näkevä rooli kaikki
    limited = not (can_manage_parties(request.user) or sees_all(request.user))
    party_qs = Party.objects.filter(pk__in=[p.pk for p in parties_of(request.user)]) if limited else Party.objects.all()
    loc_qs = Location.objects.filter(pk__in=[lo.pk for lo in locations_of(request.user)]) if limited else Location.objects.all()
    ctx = {"title": _("Parties and locations"), "tab": tab, "f": request.GET, "stages": cbv.STAGES,
           "n_parties": party_qs.count(), "n_locations": loc_qs.count(),
           "can_manage": can_manage_parties(request.user)}
    if tab == "parties":
        ps = party_qs.annotate(n=Count("events", distinct=True), n_loc=Count("locations", distinct=True))
        if stage_f:
            ps = ps.filter(stage=stage_f)
        if request.GET.get("state") in ("active", "inactive"):
            ps = ps.filter(active=request.GET["state"] == "active")
        rows = [p for p in ps if _hit(q, p.name, p.gln, p.gcp, p.city, p.region, p.business_id)]
        ctx["page"], ctx["qs"] = _page(request, rows)
    else:
        kind_f = request.GET.get("kind", "")
        ls = loc_qs.select_related("party")
        if stage_f:
            ls = ls.filter(party__stage=stage_f)
        if kind_f:
            ls = ls.filter(kind=kind_f)
        if request.GET.get("state") in ("active", "inactive"):
            ls = ls.filter(active=request.GET["state"] == "active")
        if request.GET.get("party", "").isdigit():
            ls = ls.filter(party_id=request.GET["party"])
            ctx["party_f"] = Party.objects.filter(id=request.GET["party"]).first()
        rows = [lo for lo in ls if _hit(q, lo.label, lo.gln, lo.ext, lo.party.name, lo.get_kind_display())]
        ctx["kinds"] = Location.KINDS
        if tab == "map":   # vain sijainnit, joille on annettu piste tai alue
            from django.conf import settings
            from django.urls import reverse
            from . import geo
            pts = []
            for lo in rows:
                c = (lo.lat, lo.lon) if lo.lat is not None and lo.lon is not None else geo.centroid(lo.area)
                if not c and not lo.area:
                    continue
                st = cbv.STAGE_INFO.get(lo.party.stage, {})
                pts.append({"name": lo.label, "party": lo.party.name, "kind": str(lo.get_kind_display()), "gln": lo.gln, "ext": lo.ext,
                            "lat": c[0] if c else None, "lon": c[1] if c else None, "area": lo.area, "active": lo.active,
                            "color": st.get("color", "#00bdf3"), "stage": str(st.get("label", lo.party.stage)),
                            "edit": reverse("core:location_edit", args=[lo.id]) if ctx["can_manage"] else "",
                            "events": f"{reverse('epcis:monitor')}?loc={lo.uri}"})
            ctx.update(map={"tiles": settings.MAP_TILES, "attribution": settings.MAP_ATTRIBUTION, "points": pts,
                            "t": {"edit": _("Edit"), "events": _("Events"), "inactive": _("Inactive")}},
                       n_geo=len(pts), n_nogeo=len(rows) - len(pts))
            return render(request, "core/parties.html", ctx)
        page, ctx["qs"] = _page(request, rows)
        for lo in page:
            lo.n = Event.objects.filter(Q(read_point=lo.uri) | Q(biz_location=lo.uri)).count()
        ctx["page"] = page
    return render(request, "core/parties.html", ctx)


@menu_required("products")
def products(request):
    """Kauppanimikkeet taulukkona; rivistä hypätään EPCIS-monitoriin GTIN-suodattimella."""
    q = request.GET.get("q", "").strip().lower()
    level_f = request.GET.get("level", "")
    order = {"bulk": 0, "consumer": 1, "case": 2}
    from .masterdata import can_manage_product, visible_products
    items = visible_products(request.user).select_related("owner", "contains")
    if level_f:
        items = items.filter(level=level_f)
    if request.GET.get("state") in ("active", "inactive"):
        items = items.filter(active=request.GET["state"] == "active")
    rows = sorted((i for i in items if _hit(q, i.label, i.gtin, i.brand, i.owner.name, i.berry)),
                  key=lambda i: (i.berry, order.get(i.level, 9), i.gtin))
    page, qs = _page(request, rows)
    for it in page:
        it.can_edit = can_manage_product(request.user, it)
        it.n = EventKey.objects.filter(Q(lot_key__startswith=it.gtin + "|") | Q(key__contains=f"/01/{it.gtin}")).values("event_id").distinct().count()
    return render(request, "core/products.html", {
        "title": _("Products"), "page": page, "qs": qs, "f": request.GET, "levels": TradeItem.LEVELS,
        "n_items": visible_products(request.user).count(), "can_add": can_manage_product(request.user)})


@menu_required("roles")
def roles(request):
    roles_ = list(Role.objects.select_related("group").prefetch_related("group__permissions")
                  .annotate(n_users=Count("group__user", distinct=True), n_screens=Count("screens", distinct=True)))
    for r in roles_:
        r.n_menus = sum(1 for p in r.group.permissions.all() if p.codename.startswith("menu_"))
        r.stage_info = cbv.STAGE_INFO.get(r.stage) if r.stage else None
        r.steps_list = r.step_rows()
    rows = []
    for title, items in SECTIONS:
        rows.append({"section": title})
        for key, label, icon, _u in items:
            rows.append({"key": key, "label": label, "icon": icon,
                         "cells": [{"role": r, "on": any(p.codename == f"menu_{key}" for p in r.group.permissions.all())} for r in roles_]})
    return render(request, "core/roles.html", {"title": _("Roles and menus"), "roles": roles_, "rows": rows,
                                               "n_inactive": sum(1 for r in roles_ if not r.active)})


@menu_required("roles")
@require_POST
def role_toggle(request, role_id, key):
    role = get_object_or_404(Role, id=role_id)
    if key not in ITEMS:
        return HttpResponse(status=400)
    if (role.code == "admin" or role.sees_all) and not request.user.is_superuser:
        raise PermissionDenied
    p = Permission.objects.get(content_type__app_label="core", codename=f"menu_{key}")
    if role.group.permissions.filter(id=p.id).exists():
        if role.protected and key == "roles":
            return HttpResponse(status=409)
        role.group.permissions.remove(p)
        on = False
    else:
        role.group.permissions.add(p)
        on = True
    return HttpResponse(f'<button class="tog{" on" if on else ""}" hx-post="{html.escape(request.path)}" hx-swap="outerHTML" '
                        f'aria-pressed="{str(on).lower()}"></button>')


@menu_required("roles")
@require_POST
def role_sees_all(request, role_id):
    role = get_object_or_404(Role, id=role_id)
    if not request.user.is_superuser:
        raise PermissionDenied   # kaiken näkeminen on pääkäyttäjän päätös
    role.sees_all = not role.sees_all
    role.save(update_fields=["sees_all"])
    return HttpResponse(f'<button class="tog{" on" if role.sees_all else ""}" hx-post="{html.escape(request.path)}" hx-swap="outerHTML" '
                        f'aria-pressed="{str(role.sees_all).lower()}"></button>')


def _may_assign(actor, role) -> bool:
    """Vain pääkäyttäjä antaa pääkäyttäjäroolin tai kaiken näkevän roolin (muuten käyttäjienhallinta nostaisi oikeuksia)."""
    return actor.is_superuser or not (role.code == "admin" or role.sees_all)


def _role_of(user):
    """Käyttäjän rooli (ensimmäinen ryhmä, jolla on rooli) – esihaettu groups__role."""
    for g in user.groups.all():
        try:
            return g.role
        except Role.DoesNotExist:
            continue
    return None


@menu_required("users")
def users(request):
    """Käyttäjälista; muokkaus omalla sivullaan (rooli, salasana, toimijat ja niiden sijainnit)."""
    us = list(User.objects.select_related("profile__party", "profile__location")
              .prefetch_related("groups__role", "profile__parties", "profile__locations").order_by("username"))
    for u in us:
        u.role_obj = _role_of(u)
    return render(request, "core/users.html", {"title": _("Users"), "users": us, "roles": Role.objects.filter(active=True),
                                               "parties": Party.objects.filter(active=True)})


@menu_required("users")
def user_edit(request, pk):
    """Käyttäjällä voi olla monta toimijaa ja sijaintia: hän näkee niiden tuotteet ja tiedot sekä prosessit,
    joissa toimija on osallisena, ja kirjaa vain niiden sijainneista."""
    u = get_object_or_404(User.objects.select_related("profile"), pk=pk)
    if u.is_superuser and not request.user.is_superuser:
        raise PermissionDenied   # salasanan vaihto veisi pääkäyttäjän tunnuksen
    prof, _c = Profile.objects.get_or_create(user=u)
    if request.method == "POST":
        d = request.POST
        parties = list(Party.objects.filter(id__in=d.getlist("parties")))
        locs = list(Location.objects.filter(id__in=d.getlist("locations"), party__in=parties))
        prof.parties.set(parties)
        prof.locations.set(locs)
        # nykyinen kirjaava toimija ja sijainti pysyvät omien joukossa
        if prof.party not in parties:
            prof.party = parties[0] if parties else None
        own_locs = [lo for lo in locs if prof.party and lo.party_id == prof.party.id]
        if prof.location and (prof.location.party not in parties or (own_locs and prof.location not in own_locs)):
            prof.location = own_locs[0] if own_locs else None
        prof.save()
        role = Role.objects.filter(id=d.get("role") or 0, active=True).first()
        if role and _may_assign(request.user, role):
            u.groups.set([role.group])
        u.first_name, u.last_name = (d.get("first_name") or "").strip()[:150], (d.get("last_name") or "").strip()[:150]
        if d.get("password"):
            try:
                validate_password(d["password"], u)
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
                return redirect("core:user_edit", u.pk)
            u.set_password(d["password"])
        u.save()
        messages.success(request, _("User %(u)s saved.") % {"u": u.username})
        return redirect("core:users")
    chosen_p = set(prof.parties.values_list("id", flat=True)) | ({prof.party_id} if prof.party_id else set())
    chosen_l = set(prof.locations.values_list("id", flat=True))
    rows = [{"p": p, "on": p.id in chosen_p, "locs": [{"lo": lo, "on": lo.id in chosen_l} for lo in p.locations.all()]}
            for p in Party.objects.prefetch_related("locations").order_by("name") if p.active or p.id in chosen_p]
    return render(request, "core/user_form.html", {"title": u.username, "u": u, "role": _role_of(u), "roles": Role.objects.filter(active=True),
                                                   "rows": rows})


@menu_required("users")
@require_POST
def user_new(request):
    name = (request.POST.get("username") or "").strip()
    if not name or User.objects.filter(username=name).exists():
        messages.error(request, _("Username is empty or already taken."))
        return redirect("core:users")
    password = request.POST.get("password") or ""
    if not password:
        messages.error(request, _("Give a password for the new user."))
        return redirect("core:users")
    try:
        validate_password(password, User(username=name))
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
        return redirect("core:users")
    u = User.objects.create_user(name, password=password)
    party = Party.objects.filter(id=request.POST.get("party") or 0).first()
    prof = Profile.objects.create(user=u, party=party)
    if party:
        prof.parties.add(party)
    role = Role.objects.filter(id=request.POST.get("role") or 0, active=True).first()
    if role and _may_assign(request.user, role):
        u.groups.add(role.group)
    messages.success(request, _("User %(u)s created.") % {"u": name})
    return redirect("core:user_edit", u.pk)   # seuraavaksi toimijat ja sijainnit

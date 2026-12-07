# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Mobiilikirjaus ja näyttörakentaja.

Kirjaus: käyttäjä näkee roolinsa näytöt, täyttää ne puhelimella ja palvelin muodostaa EPCIS 2.0
-tapahtuman, joka kulkee samaan vastaanottoon kuin rajapinnasta tulevat sanomat.
Pääkäyttäjä voi toimia minkä tahansa käyttäjän roolissa (toimija + sijainti).
"""
from __future__ import annotations

import json
import logging

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from chain import rules as R
from core import cbv
from core.icons import icon_names
from core.access import has_menu, menu_required
from core.i18n import LANGS, loc
from core.models import Role
from epcis.capture import capture, document, normalize_event, validate_event

from . import fields as F
from . import steps as ST
from .models import Screen

log = logging.getLogger(__name__)


def _actor(request):
    """Käyttäjä, jonka toimijana kirjataan (pääkäyttäjä voi kirjata toisen käyttäjän nimissä)."""
    u = request.user
    if u.is_superuser and request.session.get("act_as"):
        other = User.objects.filter(id=request.session["act_as"]).select_related("profile__party").first()
        if other:
            return other
    return u


def _roles_for(actor) -> list:
    """Mobiilissa valittavat roolit: käyttäjän aktiiviset roolit; pääkäyttäjä voi kirjata minkä tahansa roolin näytöillä."""
    qs = Role.objects.filter(active=True).exclude(code="admin")   # ei aktiivisen roolin näyttöjä ei tarjota
    return list(qs if actor.is_superuser else qs.filter(group__in=actor.groups.all()))


def _role_now(request, actor):
    """Valittu rooli (istunnossa), oletuksena ensimmäinen."""
    roles = _roles_for(actor)
    rid = request.session.get("m_role")
    return next((r for r in roles if r.id == rid), roles[0] if roles else None), roles


def _screens_for(actor, role=None):
    """Mobiilinäytöt: roolin omat näytöt sekä roolin prosessivaiheisiin sidotut näytöt (role=None: kaikki käyttäjän roolit).
    Roolilla voi olla monta vaihetta; jos roolille on valittu vaiheet, sen vaiheeseen sidotuista näytöistä näytetään vain
    niiden vaiheiden näytöt. Sidottu näyttö näkyy, kun käyttäjä saa kirjata vaiheen toimijan nimissä."""
    from django.db.models import Q
    roles = [role] if role is not None else _roles_for(actor)
    q = Q(pk__in=[])
    for r in roles:
        refs = [str(x).partition("/") for x in (r.steps or [])]
        if refs:   # roolin vaiheet: niihin sidotut näytöt (kenen tahansa roolin tekemät) ja roolin sitomattomat näytöt
            for code, _s, key in refs:
                q |= Q(model_code=code, step_key=key)
            q |= Q(role=r, model_code="")
        else:
            q |= Q(role=r)
    qs = Screen.objects.filter(q, active=True).select_related("role")
    mine = ST.mobile_parties(actor)
    hidden = [s.id for s in qs if s.model_code and not ST.visible_to(s, mine)]
    return qs.exclude(id__in=hidden)


def _screen_json(s, actor=None):
    shp = ST.shape(s)
    p = ST.party_for(s, actor) if actor is not None else None
    cur = getattr(getattr(actor, "profile", None), "party", None)
    return {"id": s.id, "title": s.label, "help": s.help_text, "icon": s.icon, "color": s.color, "event_type": shp["event_type"],
            "party": p.name if p is not None and cur is not None and p.id != cur.id else "",   # kirjataan toisen oman toimijan nimissä
            "biz_step": shp["biz_step"], "biz_step_label": cbv.label(cbv.BIZ_STEPS, shp["biz_step"]), "role": s.role.label,
            "fields": [{**f, "label": loc(f.get("label")) or str(F.FIELD_TYPES.get(f["type"], {}).get("label", "")),
                        "icon": F.FIELD_TYPES.get(f["type"], {}).get("icon", "fa-circle")} for f in s.fields]}


@menu_required("mobile")
def app(request):
    """Pääkäyttäjän esittelynäkymä: puhelinkehys ja kirjaus valitun käyttäjän roolissa.
    Muut ohjataan omaan puhelinosoitteeseen (mobile:phone)."""
    if not request.user.is_superuser:
        return redirect("mobile:phone")
    if request.method == "POST":
        request.session["act_as"] = int(request.POST["act_as"]) if request.POST.get("act_as", "").isdigit() else None
        return redirect("mobile:app")
    return render(request, "mobile/app.html", _app_ctx(request))


@menu_required("mobile")
def phone(request):
    """Puhelimen koko näytön kirjaus: käyttäjän oman roolin näytöt, ei kehystä eikä portaalin valikkoa."""
    return render(request, "mobile/phone.html", _app_ctx(request))


def _acting_choices(user) -> list:
    """Toimija + sijainti -parit, joiden nimissä käyttäjä voi kirjata (omat toimijat ja sijainnit; pääkäyttäjä kaikki)."""
    from core.access import locations_of
    from core.models import Location
    locs = list(Location.objects.filter(active=True).select_related("party")) if user.is_superuser else locations_of(user)
    out = []
    for p in ST.mobile_parties(user):
        mine = [lo for lo in locs if lo.party_id == p.id and lo.active]
        out += [{"value": f"{p.id}:{lo.id}", "label": f"{p.name} · {lo.label}"} for lo in mine] or [{"value": f"{p.id}:", "label": p.name}]
    return out


@menu_required("mobile")
@require_POST
def acting(request):
    """Vaihda kirjaava toimija ja sijainti käyttäjän omien välillä."""
    actor = _actor(request)
    if request.POST.get("role", "").isdigit():   # roolin valinta
        if int(request.POST["role"]) in {r.id for r in _roles_for(actor)}:
            request.session["m_role"] = int(request.POST["role"])
    prof = getattr(actor, "profile", None)
    if prof is None and actor.is_superuser and request.POST.get("acting"):
        from core.models import Profile
        prof = Profile.objects.create(user=actor)
    if prof and request.POST.get("acting") in {c["value"] for c in _acting_choices(actor)}:
        pid, lid = request.POST["acting"].split(":")
        prof.party_id, prof.location_id = int(pid), int(lid) if lid else None
        prof.save(update_fields=["party", "location"])
    nxt = request.POST.get("next") or ""
    return redirect(nxt if url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}) else "mobile:phone")


def _app_ctx(request) -> dict:
    actor = _actor(request)
    role, roles = _role_now(request, actor)
    screens = list(_screens_for(actor, role)) if role else []
    prof = getattr(actor, "profile", None)
    choices = _acting_choices(actor)
    act_users = User.objects.filter(profile__party__isnull=False).select_related("profile__party", "profile__location") \
        if request.user.is_superuser else []
    texts = {k: str(v) for k, v in {
        "scan": _("Scan"), "type": _("Type or paste a code"), "add": _("Add"), "choose": _("Choose…"), "qty": _("Quantity"),
        "lot": _("Lot"), "auto": _("created automatically"), "save": _("Record"), "saving": _("Recording…"),
        "ok": _("Recorded as an EPCIS event"), "again": _("Record another"), "back": _("Back"), "gps": _("Get location"),
        "noscan": _("Camera scanning is not supported in this browser. Type the code instead."),
        "suggest": _("Suggestions"), "date": _("Date"), "variety": _("Variety"), "field": _("Field"),
        "brix": _("Sugar content °Brix"), "class": _("Quality class"), "temp": _("°C"), "kg": _("kg"), "pcs": _("pcs"),
        "remove": _("Remove"), "show": _("Show the EPCIS event"), "monitor": _("Open in the monitor"), "process": _("Show the process"),
        "required": _("required"), "none": _("Nothing to choose from"), "stock": _("From stock"),
        "lotcode": _("Scan or type the lot label (GTIN + lot)"),
        "failed": _("Recording failed. Check the connection and try again."),
        "expired": _("Your session has expired. Log in again and record the event once more."),
    }.items()}
    return {"title": _("Mobile capture"), "screens": [_screen_json(s, actor) for s in screens], "actor": actor,
            "party": prof.party if prof else None, "location": prof.location if prof else None, "texts": texts,
            "act_users": act_users, "act_as": request.session.get("act_as"),
            "acting": choices if len(choices) > 1 else [], "roles": roles, "role_now": role, "acting_now": f"{prof.party_id}:{prof.location_id or ''}" if prof else "",
            "phone_url": request.build_absolute_uri(reverse("mobile:phone"))}


@menu_required("mobile")
def options(request, sid):
    actor = _actor(request)
    s = get_object_or_404(_screens_for(actor), id=sid)
    return JsonResponse(F.options(actor, s))


@menu_required("mobile")
@require_POST
def submit(request, sid):
    actor = _actor(request)
    s = get_object_or_404(_screens_for(actor), id=sid)
    party = ST.party_for(s, actor) if getattr(actor, "profile", None) else None
    if party is None:
        return JsonResponse({"ok": False, "errors": [_("Your user is not linked to a party.")]}, status=400)
    try:
        data = json.loads(request.body or "{}")
        evs, errors = F.build_events(s, data if isinstance(data, dict) else {}, actor)
        # kaikki sanomat tarkistetaan ennen tallennusta, jotta lava ei jää puolittain kirjatuksi
        for ev in evs if not errors else []:
            errors += validate_event(normalize_event(ev))[0]
        if errors:
            return JsonResponse({"ok": False, "errors": errors}, status=400)
        job = capture(document(evs), via="mobile", party=party, user=request.user)
    except Exception:  # puhelimelle aina JSON-vastaus, ei virhesivua
        log.exception("mobile submit failed: screen %s, user %s", sid, actor.username)
        return JsonResponse({"ok": False, "errors": [_("The event could not be recorded. Check the values and try again.")]}, status=500)
    if job.n_events < len(evs):
        msgs = [m for e in job.errors for m in e["errors"]] + [w["warning"] for w in job.warnings]
        return JsonResponse({"ok": False, "errors": msgs or [_("The event was rejected.")]}, status=400)
    e = job.events.first()
    from epcis.trace import resolve_lots
    lots = resolve_lots(e)
    return JsonResponse({"ok": True, "event": e.doc, "id": e.id, "warnings": [w["warning"] for w in job.warnings],
                         "monitor": f"/epcis/event/{e.id}/",
                         "process": f"/epcis/process/{lots[0].replace('|', '/')}/" if lots else None})


# ------------------------------------------------------------------ rakentaja
def _superuser_only(request):
    """Näyttörakentaja muuttaa sitä, mitä muut kirjaavat: vain pääkäyttäjä."""
    if not request.user.is_superuser:
        raise PermissionDenied


@menu_required("builder")
def builder(request):
    _superuser_only(request)
    roles = list(Role.objects.filter(active=True).exclude(code="admin"))
    role = next((r for r in roles if r.code == request.GET.get("role")), roles[0] if roles else None)
    screens = list(Screen.objects.filter(role=role)) if role else []
    sel = next((s for s in screens if str(s.id) == request.GET.get("screen")), screens[0] if screens else None)
    data = {
        "screen": {"id": sel.id, "title": sel.title, "help": sel.help, "icon": sel.icon, "color": sel.color,
                   "event_type": sel.event_type, "action": sel.action, "biz_step": sel.biz_step,
                   "disposition": sel.disposition, "fields": sel.fields, "active": sel.active,
                   "step": f"{sel.model_code}/{sel.step_key}" if sel.model_code else ""} if sel else None,
        "steps": ST.choices(), "ilmd": R.ilmd_options(), "icons": icon_names(),
        "writes": {k: sorted(v) for k, v in ST.WRITES.items()}, "transform_writes": sorted(ST.TRANSFORM_WRITES),
        "palette": F.palette(), "langs": LANGS, "lang": request.LANGUAGE_CODE[:2],
        "event_types": {k: str(v) for k, v in cbv.EVENT_TYPES.items() if k != "AssociationEvent"},
        "biz_steps": {k: str(v) for k, v in cbv.BIZ_STEPS.items()},
        "dispositions": {k: str(v) for k, v in cbv.DISPOSITIONS.items()},
        "stages": {k: str(v["label"]) for k, v in cbv.STAGE_INFO.items()},
        "save_url": f"/m/builder/{sel.id}/save/" if sel else "",
        "t": {k: str(v) for k, v in {
            "screen": _("Screen"), "field": _("Field"), "title": _("Title"), "help": _("Instruction"), "icon": _("Icon"),
            "color": _("Colour"), "etype": _("Event type"), "action": _("Action"), "bizstep": _("Business step"),
            "disp": _("Disposition"), "label": _("Label"), "required": _("Required"), "multiple": _("Several codes"),
            "source": _("Suggestions"), "src_incoming": _("Incoming to me"), "src_mine": _("My pallets"),
            "src_transit": _("In transit"), "src_received": _("Received pallets"), "target": _("EPCIS target"), "level": _("Product level"),
            "lvl_any": _("Any"), "lvl_bulk": _("Bulk (kg)"), "lvl_consumer": _("Consumer pack"), "lvl_case": _("Case"),
            "lot_mode": _("Lot"), "lot_auto": _("Automatic"), "lot_manual": _("Typed"), "lot_stock": _("From stock"),
            "stage": _("Receiver stage"), "tx": _("Document type"), "days": _("Days"), "text": _("Text"),
            "drop": _("Drag fields here"), "saved": _("Saved"), "preview": _("EPCIS event this screen creates"),
            "select": _("Select a field in the phone to edit it."), "submit": _("Record"), "delete": _("Remove"),
            "active": _("Active"), "step": _("Process step"), "no_step": _("Not linked to a process step"),
            "step_hint": _("The event type, business step and disposition come from the step, and the screen is shown only to users recording as the party of the step. Products come from the process and the receiver is the party of the next step."),
            "from_step": _("from the process step"), "add_step_fields": _("Add the fields of the step"),
            "needs": _("Lot data required by the checks of the step"), "covered": _("written by this screen"),
            "missing": _("missing: add a field"), "key": _("Lot data field"), "input": _("Input"),
            "in_text": _("Text"), "in_date": _("Date"), "in_number": _("Number"), "icon_pick": _("Choose an icon"),
            "icon_search": _("Search icons…"), "lost": _("The linked step is no longer in a process in use.")}.items()},
    }
    return render(request, "mobile/builder.html", {"title": _("Screen builder"), "roles": roles, "role": role,
                                                   "can_roles": has_menu(request.user, "roles"),
                                                   "screens": screens, "sel": sel, "data": data})


@menu_required("builder")
@require_POST
def builder_save(request, sid):
    _superuser_only(request)
    s = get_object_or_404(Screen.objects.exclude(role__code="admin"), id=sid)
    try:
        d = json.loads(request.body or "{}")
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return JsonResponse({"ok": False}, status=400)
    for k in ("title", "help", "icon", "color", "event_type", "action", "biz_step", "disposition", "fields", "active"):
        if k in d:
            setattr(s, k, d[k])
    if "step" in d:   # "malli/vaihe" tai tyhjä
        code, _sep, key = (d.get("step") or "").partition("/")
        s.model_code, s.step_key = code[:60], key[:40]
        _add_role_step(s.role, s)
        if s.model_code:   # pohja talteen myös näytölle (näkyy, jos sidonta myöhemmin puretaan)
            m, st = ST.linked(s)
            if st:
                shp = ST.shape(s)
                s.event_type, s.action, s.biz_step, s.disposition = shp["event_type"], shp["action"] or "OBSERVE", shp["biz_step"], shp["disposition"]
    s.save()
    return JsonResponse({"ok": True})


def _add_role_step(role, s):
    """Vaiheeseen sidottu näyttö: vaihe roolin vaiheisiin, jos roolille on valittu vaiheet (muuten näyttö ei näkyisi)."""
    ref = f"{s.model_code}/{s.step_key}"
    if s.model_code and role.steps and ref not in role.steps:
        role.steps = list(role.steps) + [ref]
        role.save(update_fields=["steps"])


def _role_for_step(code, key):
    """Prosessin vaiheesta tehtävän näytön rooli: vaiheen toimijan käyttäjien rooli, muuten ensimmäinen rooli."""
    from chain.models import ProcessModel
    m = ProcessModel.objects.filter(code=code, status="active").first()
    st = m.steps.filter(key=key).first() if m else None
    roles = Role.objects.filter(active=True).exclude(code="admin")
    ref = f"{code}/{key}"
    r = next((r for r in roles if ref in (r.steps or [])), None)
    if r:
        return r
    if st and st.party:
        r = roles.filter(group__user__profile__parties__gln=st.party).first() or roles.filter(group__user__profile__party__gln=st.party).first()
        if r:
            return r
    return roles.first()


def _new_field(f: dict) -> dict:
    """Kenttä ehdotuksesta: tunniste, oletusotsikko ja pakollisuus kuten rakentajassa lisättäessä."""
    import secrets
    t = f["type"]
    out = {"id": t[:2] + secrets.token_hex(3), "label": dict(F.DEFAULT_LABELS.get(t, {})),
           "required": t not in ("note", "gps", "info"), **f}
    if t == "scan_sscc":
        out = {"multiple": True, "target": "epcList", **out}
    if t == "product_qty":
        out = {"level": "", "lot_mode": "auto", "target": "quantityList", **out}
    if t == "lot_data":
        from django.utils import translation
        names = dict(R.ILMD_FIELDS)
        out["label"] = {}
        for lg in LANGS:
            with translation.override(lg):
                out["label"][lg] = str(names.get(f["key"], f["key"]))
        out.setdefault("input", "date" if "Date" in f["key"] else "text")
    return out


@menu_required("builder")
@require_POST
def builder_new(request):
    _superuser_only(request)
    role = Role.objects.filter(code=request.POST.get("role") or "", active=True).exclude(code="admin").first()
    if role is None and request.POST.get("model") and request.POST.get("step"):
        role = _role_for_step(request.POST["model"], request.POST["step"])
    if role is None:
        messages.warning(request, _("Create a role first in Roles and menus. Mobile screens belong to a role."))
        return redirect("mobile:builder")
    s = Screen.objects.create(role=role, title={lg: {"fi": "Uusi näyttö", "en": "New screen", "sv": "Ny vy", "de": "Neue Ansicht"}[lg] for lg in LANGS},
                              help={}, icon="fa-qrcode", color=role.color, event_type="ObjectEvent", action="OBSERVE",
                              biz_step="receiving", disposition="in_progress", fields=[], order=99)
    # prosessimallin vaiheesta: sidonta, nimi, ikoni ja vaiheen kentät valmiiksi
    code, key = request.POST.get("model") or "", request.POST.get("step") or ""
    if code and key:
        s.model_code, s.step_key = code[:60], key[:40]
        _add_role_step(role, s)
        m, st = ST.linked(s)
        if st:
            shp = ST.shape(s)
            s.event_type, s.action, s.biz_step, s.disposition = shp["event_type"], shp["action"] or "OBSERVE", shp["biz_step"], shp["disposition"]
            s.title, s.icon, s.color = dict(st.name), st.icon, st.color
            s.fields = [_new_field(f) for f in ST.suggested(m, st)]
        else:
            s.model_code = s.step_key = ""
        s.save()
    return redirect(f"/m/builder/?role={role.code}&screen={s.id}")


@menu_required("builder")
@require_POST
def builder_delete(request, sid):
    _superuser_only(request)
    s = get_object_or_404(Screen.objects.exclude(role__code="admin"), id=sid)
    code = s.role.code
    s.delete()
    return redirect(f"/m/builder/?role={code}")

# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Prosessimallien hallinta: pääprosessit ja toimijan sisäiset prosessit.

Pääprosessia muokkaa käyttäjä, jolla on oikeus chain.edit_main_process. Tallennettu malli on käytössä heti;
sopimista, versioita tai hyväksyntöjä ei ole. Bluupick-rajapinta välittää mallin osallisille.
Sisäistä prosessia muokkaa toimijan oma käyttäjä.
"""
from __future__ import annotations

import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core import cbv
from core.access import has_menu, menu_required, parties_of, sees_all
from core.i18n import LANGS
from core.icons import icon_names
from core.models import Party, TradeItem
from epcis.peers import push_all

from . import engine, exchange
from . import rules as R
from .models import ProcessModel


def can_edit_main(user) -> bool:
    return user.is_superuser or user.has_perm("chain.edit_main_process")


def kind_labels():
    return {"origin": _("Origin"), "transform": _("Transformation"), "logistics": _("Logistics"), "sale": _("Sale"),
            "consumer": _("Consumer"), "other": _("Other")}


def status_labels():
    return {"active": _("In use"), "retired": _("Not in use")}


@menu_required("process_models")
def model_list(request):
    gln_names = dict(Party.objects.values_list("gln", "name"))
    rows = []
    every = sees_all(request.user) or can_edit_main(request.user)
    my_glns = {p.gln for p in parties_of(request.user)}
    for m in ProcessModel.objects.prefetch_related("items", "steps").order_by("status", "code"):
        if not every and not (my_glns & engine.model_glns(m)):   # mukana yhdessäkin vaiheessa -> koko prosessi
            continue
        rows.append({"code": m.code, "current": m, "parties": [gln_names.get(g, g) for g in m.participants or []]})
    used = {gt for r in rows if r["current"].active for gt in r["current"].items.values_list("gtin", flat=True)}
    no_model = TradeItem.objects.filter(active=True).exclude(gtin__in=used) if every else TradeItem.objects.none()
    # prosessit kuvana (laatikon suurennuslasi): kaikki vaiheet ja reitit samassa kaaviossa kuin erän matka prosessisivulla
    pictures = [{"name": r["current"].label, "status": status_labels()[r["current"].status],
                 "steps": [{"key": s.key, "name": s.label, "icon": s.icon, "color": s.color, "next": list(s.next or []), "next_colors": dict(s.next_colors or {}),
                            "party": gln_names.get(s.party, s.party) if s.party else "",
                            "biz": str(cbv.BIZ_STEPS.get((s.biz_steps or [""])[0], (s.biz_steps or [""])[0]))}
                           for s in r["current"].steps.all()]} for r in rows]
    return render(request, "chain/list.html", {
        "title": _("Process models"), "rows": rows, "can_main": can_edit_main(request.user),
        "status_labels": status_labels(), "no_model": no_model,
        "pictures": {"models": pictures, "t": {
            "title": _("Process as a picture"), "any_party": _("Any participating party"), "any_bizstep": _("Any business step"),
            "empty": _("No steps yet."), "none": _("No process models yet."),
            "hint": _("All steps and every route in one picture, drawn like the journey of a lot on the process page: a branch shows the alternatives side by side, and the branches join again.")}}})


def _editor_data(request, defn, mode, readonly, extra=None):
    from mobile.models import Screen
    levels = {k: str(v) for k, v in TradeItem.LEVELS}
    screens = [{"id": s.id, "title": s.label, "stage": s.role.stage, "biz_step": s.biz_step, "event_type": s.event_type,
                "icon": s.icon, "color": s.color, "role": s.role.code, "model": s.model_code, "step": s.step_key}
               for s in Screen.objects.filter(active=True).select_related("role")]
    return {
        "mode": mode, "readonly": readonly, "defn": defn, "langs": LANGS, "lang": request.LANGUAGE_CODE[:2],
        "rules": R.catalog("main"), "kinds": kind_labels(),
        "stages": {k: str(v["label"]) for k, v in cbv.STAGE_INFO.items() if k != "consumer"},
        "biz_steps": {k: str(v) for k, v in cbv.BIZ_STEPS.items()},
        "event_types": {k: str(v) for k, v in cbv.EVENT_TYPES.items() if k != "AssociationEvent"},
        "items": [{"gtin": i.gtin, "label": f"{i.label} · {levels.get(i.level, i.level)}", "owner": i.owner.gln}
                  for i in TradeItem.objects.select_related("owner").order_by("owner__name", "gtin")
                  if i.active or i.gtin in (defn.get("items") or [])],
        "parties": [{"gln": p.gln, "name": p.name, "stage": engine.stage_label(p.stage), "st": p.stage}
                    for p in Party.objects.exclude(stage__in=["authority", "network", "consumer"])
                    if p.active or p.gln in (defn.get("participants") or [])],
        "screens": screens, "icons": icon_names(), "can_builder": has_menu(request.user, "builder"), "ilmd": R.ilmd_options(), "usage": engine.event_usage(defn.get("participants"), defn.get("items")) if mode == "main" else {},
        **(extra or {}),
        "t": {k: str(v) for k, v in {
            "general": _("Process"), "name": _("Name"), "desc": _("Description"),
            "participants": _("Participating parties and products"), "th_party": _("Party"), "th_product": _("Product"),
            "pick_party": _("Choose a party"), "party_only": _("Party only, no product"), "no_free_items": _("No more products: party only"),
            "add_row": _("Add row"), "no_rows": _("No parties yet. Choose a party and its product and press Add row."),
            "events_short": _("events"),
            "row_locked": _("A row with EPCIS events in this process cannot be removed. Delete the events in the EPCIS monitor first."), "steps": _("Steps of the process"),
            "add_step": _("Add step"), "step": _("Step"), "key": _("Key"), "kind": _("Kind"), "icon": _("Icon"), "color": _("Colour"),
            "etypes": _("Event types (empty = all)"),
            "required": _("Required step"), "consumer": _("Shown to the consumer"), "consumer_label": _("Label for the consumer"),
            "rules": _("Checks"), "add_rule": _("Add check"), "severity": _("When the check fails"), "sev_warn": _("Attention"),
            "sev_fail": _("Not verified"), "public": _("Shown to the consumer"), "remove": _("Remove"), "left": _("Move earlier"),
            "right": _("Move later"), "saved": _("Saved"), "select": _("Select a step to edit it."),
            "screens": _("Mobile screens that record this step"), "no_screens": _("No mobile screen records this step yet."),
            "drag": _("Drag the step to change the order"),
            "next": _("Next steps"), "next_default": _("Not chosen: the next step in order"),
            "next_hint": _("Choose several when the route branches, e.g. from the wholesaler to a terminal or straight to a store. Several steps can lead to the same step, where the branches join. The route of each lot comes from the receiver of its shipments."),
            "route": _("Route"), "route_hint": _("The steps as a route. A branch shows the alternatives; the lot takes one or, when it is split, several of them."),
            "line_color": _("Line colours"), "line_default": _("Default colour"),
            "line_color_hint": _("The colour of the line to each next step in the process pictures, e.g. to highlight one route. Press – to return to the default colour."),
            "new_screen": _("New mobile screen for this step"), "save_first": _("Save the process first."),
            "readonly": _("You can view the process but not change it."), "empty": _("No steps yet."),
            "match": _("An event belongs to the first step whose party, business step and event type it matches."),
            "any": _("any"), "none": _("–"), "back": _("Process"), "error": _("Saving failed"), "unsaved": _("Unsaved changes"),
            "what": _("What is this?"), "party": _("Party of the step"), "any_party": _("Any participating party"),
            "party_hint": _("The party who records this step. One step has one party; choosing it also adds the party to the participating parties."),
            "old_stage": _("Earlier limited by party stage"), "bizstep": _("Business step"), "any_bizstep": _("Any business step"),
            "bizstep_hint": _("What happens in the step (CBV bizStep), e.g. harvesting, packing, shipping or receiving. One business step per step."),
            "many_bizsteps": _("Earlier several business steps"), "kind_hint": _("Origin, transformation, logistics or sale: used in checks and on the consumer page."),
            "key_hint": _("Short technical name of the step, letters and digits without spaces. Checks refer to it."),
            "icon_hint": _("Click to choose the icon of the step from all icons."),
            "icon_pick": _("Choose an icon"), "ilmd_add": _("Add a lot data field…"), "ilmd_other": _("Other field…"),
            "ilmd_prompt": _("Name of the lot data field exactly as in the message, e.g. cbvmda:harvestStartDate"), "icon_search": _("Search icons…"),
            "rules_hint": _("Choose a check from the list and press Add check. Then fill in its fields: the text under each field tells what to write there. An empty field uses the default."),
            "no_rules": _("No checks yet."), "no_params": _("This check needs no settings."),
            "sev_info": _("Attention = the lot gets a yellow note but remains verified. Not verified = the lot is not verified. Shown to the consumer = the result is shown on the berry passport."),
            "info_general": _("Name and describe the process in each language. Add the participating parties and products as rows: choose the party, then one of its products (or party only, e.g. a carrier) and press Add row. Only events recorded by the parties about the products join the process. A row whose product or party already has EPCIS events in the process is locked until the events are deleted."),
            "info_steps": _("The steps of the process in order, from origin to the consumer. Press Add step and choose the party and business step of the step below. An event belongs to the first step whose party, business step and event type it matches. Drag a step to another place or move it with the arrows; the order comes from here, not from the recording time. A step continues to the next step in order unless you choose its next steps: several next steps make a branch, and the branches can join again in a later step."),
            "info_step": _("Settings of the selected step. Party = who records the step (one party per step). Business step = what happens (one per step). Event types = which EPCIS event types are accepted, none ticked = all. Next steps = where the route continues; several make a branch. Required step = the lot waits for this record when the step is on its route. Shown to the consumer = the step is part of the journey on the berry passport."),
            "info_rules": _("Checks are run on every lot of the process. Each check is independent of the product: choose the check, then fill in its fields. The info button of a check tells what each field means.")}.items()},
    }


@menu_required("process_models")
def model_edit(request, pk):
    m = get_object_or_404(ProcessModel, pk=pk)
    mine = {p.gln for p in parties_of(request.user)} & engine.model_glns(m)
    if not (sees_all(request.user) or can_edit_main(request.user) or mine):
        raise Http404
    readonly = not can_edit_main(request.user)
    data = _editor_data(request, engine.definition(m), "main", readonly, {"save_url": f"/process-models/{m.pk}/save/"})
    return render(request, "chain/editor.html", {
        "title": m.label, "m": m, "data": data, "readonly": readonly, "can_main": can_edit_main(request.user),
        "status_labels": status_labels()})


@menu_required("process_models")
@require_POST
def model_save(request, pk):
    m = get_object_or_404(ProcessModel, pk=pk)
    if not can_edit_main(request.user):
        raise PermissionDenied
    d = json.loads(request.body or "{}")
    d.update({"code": m.code})
    # toimijaa tai tuotetta, jolla on prosessissa EPCIS-sanomia, ei voi poistaa ennen kuin sanomat on poistettu
    old = engine.definition(m)
    use = engine.event_usage(old["participants"], old["items"])
    keep_items, keep_parts = set(d.get("items") or []), set(d.get("participants") or []) | {s.get("party") for s in d.get("steps") or []}
    gone = [g for g in use["items"] if g not in keep_items] + [g for g in use["parties"] if g not in keep_parts]
    if gone:
        names = dict(Party.objects.values_list("gln", "name")) | {t.gtin: t.label for t in TradeItem.objects.filter(gtin__in=gone)}
        return JsonResponse({"ok": False, "error": _("%(x)s has EPCIS events in this process and cannot be removed. Delete the events in the EPCIS monitor first.")
                             % {"x": ", ".join(names.get(g, g) for g in gone)}}, status=400)
    try:
        exchange.write(m, d)
    except exchange.ExchangeError as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=400)
    m.updated_by = request.user
    m.origin = "local"   # muokattu malli on omamme: toisesta järjestelmästä tuleva ei enää kirjoita sen yli
    m.save()
    push_all()   # käytössä heti; malli lähtee osallisten Bluupick-järjestelmiin
    return JsonResponse({"ok": True})


@menu_required("process_models")
@require_POST
def model_new(request):
    if not can_edit_main(request.user):
        raise PermissionDenied
    code = slugify(request.POST.get("name") or request.POST.get("code") or "")[:60] or "process"
    n, i = code, 2
    while ProcessModel.objects.filter(code=n).exists():
        n, i = f"{code}-{i}", i + 1
    m = ProcessModel.objects.create(code=n, version=1, status="active", updated_by=request.user,
                                    name={lg: request.POST.get("name") or n for lg in LANGS})
    return redirect("chain:edit", m.pk)


@menu_required("process_models")
@require_POST
def model_action(request, pk, action):
    m = get_object_or_404(ProcessModel, pk=pk)
    if not can_edit_main(request.user):
        raise PermissionDenied
    if action == "state":
        m.status = "retired" if m.active else "active"
        m.updated_by = request.user
        m.save()
        push_all()
        messages.success(request, _("The process is in use.") if m.active else _("The process is no longer in use."))
    elif action == "delete":
        m.delete()
        messages.success(request, _("Process deleted. The recorded events are kept."))
        return redirect("chain:list")
    else:
        raise Http404
    return redirect("chain:edit", m.pk)

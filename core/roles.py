# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Roolien ylläpito: roolit luodaan vapaasti, valikot annetaan roolille.

Rooli on Djangon ryhmä, jolla on näyttönimi neljällä kielellä, ikoni, väri ja ketjun vaihe. Roolilla on kaksi
tilaa: aktiivinen ja ei aktiivinen. Jos roolin alla on tehty asioita (käyttäjiä, mobiilinäyttöjä tai käyttäjien
kirjaamia tapahtumia), roolia ei voi poistaa, vaan se merkitään ei aktiiviseksi: ei aktiivista roolia ei voi
valita käyttäjälle, sen valikko-oikeudet eivät ole voimassa eikä sen mobiilinäyttöjä tarjota. Pääkäyttäjäroolia
ei voi poistaa eikä merkitä ei aktiiviseksi.
"""
from __future__ import annotations

import re

from django.contrib import messages
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .access import menu_required
from .i18n import LANGS
from .masterdata import _int, _lang_values, _next
from .menu import ITEMS, SECTIONS
from .models import STAGE_CHOICES, Role

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ICON = re.compile(r"^fa-[a-z0-9-]{1,36}$")


def _menu_perms(keys) -> list:
    return list(Permission.objects.filter(content_type__app_label="core", codename__in=[f"menu_{k}" for k in keys]))


def _set_menus(role: Role, keys: set) -> None:
    """Roolin valikko-oikeudet = annetut avaimet; muut (mallikohtaiset) oikeudet säilyvät."""
    other = list(role.group.permissions.exclude(codename__startswith="menu_"))
    role.group.permissions.set(_menu_perms(keys) + other)


def _group_name(names: dict, code: str) -> str:
    base = (names.get("en") or names.get("fi") or code).strip()[:120]
    if not Group.objects.filter(name=base).exists():
        return base
    return f"{base} ({code})"[:150]


@menu_required("roles")
def role_edit(request, pk=None):
    role = get_object_or_404(Role.objects.select_related("group"), pk=pk) if pk else Role(icon="fa-user", color="#00bdf3")
    if role.pk and (role.code == "admin" or role.sees_all) and not request.user.is_superuser:
        raise PermissionDenied   # pääkäyttäjä- ja kaiken näkevää roolia muokkaa vain pääkäyttäjä
    usage = role.usage() if role.pk else {"users": 0, "screens": 0, "events": 0}
    menus = {p.codename[5:] for p in role.group.permissions.all() if p.codename.startswith("menu_")} if role.pk else set()
    errors = {}
    if request.method == "POST":
        d = request.POST
        names = _lang_values(d, "name")
        if not names:
            errors["name"] = _("Name is required in at least one language.")
        code = role.code if role.pk else slugify(d.get("code") or names.get("en") or "")[:40]
        if not role.pk:
            if not code:
                errors["code"] = _("Code is required.")
            elif Role.objects.filter(code=code).exists():
                errors["code"] = _("Another role already has this code.")
        icon = (d.get("icon") or "").strip().lower()
        if icon and not icon.startswith("fa-"):
            icon = "fa-" + icon
        if icon and not _ICON.match(icon):
            errors["icon"] = _("Give a Font Awesome icon class, for example fa-truck.")
        color = (d.get("color") or "").strip()
        menus = {k for k in ITEMS if d.get(f"menu_{k}")}
        if role.protected:
            menus.add("roles")   # pääkäyttäjä ei voi lukita itseään ulos roolien ylläpidosta
        # kentät olioon ennen tarkistusta, jotta virheen jälkeen lomake näyttää syötetyt arvot
        role.names, role.code = names, code
        role.icon = icon or "fa-user"
        role.color = color if _COLOR.match(color) else (role.color or "#00bdf3")
        valid = {c["value"] for c in step_choices()}
        role.steps = [v for v in dict.fromkeys(d.getlist("steps")) if v in valid]
        role.stage = stage_of_steps(role.steps) or (role.stage if role.stage in dict(STAGE_CHOICES) else "")
        if request.user.is_superuser:   # kaiken näkeminen on pääkäyttäjän päätös
            role.sees_all = bool(d.get("sees_all"))
        role.order = min(_int(d.get("order"), 50), 999)
        if not errors:
            with transaction.atomic():
                new = not role.pk
                if new:
                    role.group = Group.objects.create(name=_group_name(names, code))
                    role.active = True
                role.save()
                _set_menus(role, menus)
            messages.success(request, _("Role %(n)s saved.") % {"n": role.label})
            return redirect("core:roles")
    sections = [(title, [(k, label, icon, k in menus) for k, label, icon, _u in items]) for title, items in SECTIONS]
    chosen = set(role.steps or [])
    groups = {}
    for c in step_choices():
        groups.setdefault(c["model"], []).append({**c, "on": c["value"] in chosen})
    lost = [r for r in (role.step_rows() if role.pk else []) if r["lost"]]
    return render(request, "core/role_form.html", {
        "title": role.label if role.pk else _("New role"), "role": role, "usage": usage, "errors": errors, "langs": LANGS,
        "step_groups": list(groups.items()), "lost_steps": lost, "sections": sections})


def step_choices() -> list[dict]:
    """Valittavat prosessin ketjun vaiheet: käytössä olevien mallien vaiheet (ei kuluttajavaihetta) toimijoineen."""
    from chain.models import ProcessModel
    from .models import Party
    names = dict(Party.objects.values_list("gln", "name"))
    out = []
    for m in ProcessModel.objects.filter(status="active").prefetch_related("steps").order_by("code"):
        for st in m.steps.all():
            if st.kind != "consumer":
                out.append({"value": f"{m.code}/{st.key}", "model": m.label, "label": st.label, "icon": st.icon, "color": st.color,
                            "party": names.get(st.party, "")})
    return out


def stage_of_steps(refs) -> str:
    """Roolin ketjuvaihe (monitorin suodatin) ensimmäisen vaiheen toimijasta."""
    from chain.models import Step
    from .models import Party
    for ref in refs or []:
        code, _s, key = ref.partition("/")
        st = Step.objects.filter(model__code=code, model__status="active", key=key).exclude(party="").first()
        p = Party.objects.filter(gln=st.party).first() if st else None
        if p and p.stage in dict(STAGE_CHOICES):
            return p.stage
    return ""


@menu_required("roles")
@require_POST
def role_state(request, pk):
    role = get_object_or_404(Role, pk=pk)
    if role.protected:
        messages.error(request, _("The administrator role is always active."))
        return redirect(_next(request, "core:roles"))
    role.active = not role.active
    role.save(update_fields=["active"])
    messages.success(request, (_("%(n)s is active.") if role.active else _("%(n)s is marked inactive.")) % {"n": role.label})
    return redirect(_next(request, "core:roles"))


@menu_required("roles")
@require_POST
def role_delete(request, pk):
    role = get_object_or_404(Role.objects.select_related("group"), pk=pk)
    if not role.deletable:
        if role.protected:
            messages.error(request, _("The administrator role cannot be deleted."))
        else:
            messages.error(request, _("%(n)s has users, mobile screens or recorded events and cannot be deleted. Mark it inactive instead.") % {"n": role.label})
        return redirect("core:role_edit", role.pk)
    name = role.label
    role.group.delete()   # ryhmän poisto poistaa myös roolin
    messages.success(request, _("%(n)s deleted.") % {"n": name})
    return redirect("core:roles")

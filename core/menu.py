# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Valikkorekisteri: jokaisella kohdalla on oma oikeus core.menu_<avain>.
Järjestys: näkymät ensin, ylläpito viimeisenä (työpöytä poistettu tyhjästä instanssista)."""
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

SECTIONS = [
    (_("EPCIS"), [
        ("parties", _("Parties and locations"), "fa-location-dot", "core:parties"),
        ("process", _("Processes"), "fa-diagram-project", "epcis:processes"),
        ("process_models", _("Process models"), "fa-sitemap", "chain:list"),
        ("monitor", _("EPCIS monitor"), "fa-wave-square", "epcis:monitor"),
    ]),
    (_("Berry passport"), [
        ("passports", _("Berry passports"), "fa-passport", "passport:list"),
    ]),
    (_("Records"), [
        ("mobile", _("Mobile capture"), "fa-mobile-screen-button", "mobile:app"),
        ("capture", _("Capture events"), "fa-file-import", "epcis:capture_page"),
        ("builder", _("Screen builder"), "fa-pen-ruler", "mobile:builder"),
    ]),
    (_("AI assistant"), [
        ("assistant", _("AI assistant"), "fa-wand-magic-sparkles", "assistant:page"),
    ]),
    (_("Master data"), [
        ("products", _("Products"), "fa-barcode", "core:products"),
    ]),
    (_("Administration"), [
        ("connections", _("Bluupick interfaces"), "fa-plug", "epcis:connections"),
        ("ai_settings", _("AI settings"), "fa-sliders", "assistant:settings_page"),
        ("roles", _("Roles and menus"), "fa-user-shield", "core:roles"),
        ("users", _("Users"), "fa-users", "core:users"),
    ]),
]

ITEMS = {k: (label, icon, url) for _s, items in SECTIONS for k, label, icon, url in items}


def perm(key: str) -> str:
    return f"core.menu_{key}"


def for_user(user, current: str = ""):
    from .access import menu_keys
    keys = menu_keys(user)
    out = []
    for title, items in SECTIONS:
        visible = []
        for key, label, icon, url in items:
            if key in keys:
                it = {"key": key, "label": label, "icon": icon, "url": reverse(url), "active": current == key}
                if key == "mobile" and not user.is_superuser:   # muille puhelinnäkymä omaan ikkunaan
                    it.update(url=reverse("mobile:phone"), blank=True)
                visible.append(it)
        if visible:
            out.append({"title": title, "items": visible})
    return out

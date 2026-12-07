# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.conf import settings

from . import menu
from .access import has_menu, party_of


def site(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"static_v": settings.STATIC_VERSION}
    prof = getattr(user, "profile", None)
    return {
        "nav": menu.for_user(user, getattr(request, "menu_key", "")),
        "my_party": party_of(user),
        "theme": prof.theme if prof else "dark",
        "can_ai": has_menu(user, "assistant"),
        "can_monitor": has_menu(user, "monitor"),
        "can_passports": has_menu(user, "passports"),
        "static_v": settings.STATIC_VERSION,
    }

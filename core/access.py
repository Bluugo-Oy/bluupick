# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Näkymien oikeustarkistus valikkokohdan mukaan sekä käyttäjän toimija/näkyvyys.

Valikko-oikeudet ovat roolin (Django-ryhmän) permissioneita core.menu_<avain>. Ei aktiivisen roolin oikeudet
eivät ole voimassa: käyttäjä, jonka ainoa rooli on merkitty ei aktiiviseksi, ei näe yhtään valikkoa.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from .menu import ITEMS


def client_ip(request) -> str:
    """Pyynnön osoite. Proxyn takana (BEPCIS_BEHIND_PROXY=1) proxyn lisäämä viimeinen X-Forwarded-For -arvo,
    muuten REMOTE_ADDR (muuten kaikki asiakkaat näyttäisivät proxyn osoitteelta)."""
    from django.conf import settings
    if settings.BEHIND_PROXY:
        fwd = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if fwd:
            return fwd
    return request.META.get("REMOTE_ADDR", "")


def menu_keys(user) -> set:
    """Valikkoavaimet, joihin käyttäjällä on oikeus (välimuistissa käyttäjäoliossa pyynnön ajan)."""
    cached = getattr(user, "_menu_keys", None)
    if cached is not None:
        return cached
    if not user.is_authenticated or not user.is_active:
        keys = set()
    elif user.is_superuser:
        keys = set(ITEMS)
    else:
        from django.contrib.auth.models import Permission
        q = Permission.objects.filter(content_type__app_label="core", codename__startswith="menu_").filter(
            Q(user=user) | Q(group__user=user, group__role__isnull=True) | Q(group__user=user, group__role__active=True))
        keys = {c[5:] for c in q.values_list("codename", flat=True).distinct()} & set(ITEMS)
    try:
        user._menu_keys = keys
    except AttributeError:
        pass
    return keys


def has_menu(user, key: str) -> bool:
    return key in menu_keys(user)


def menu_required(key):
    def deco(view):
        @login_required
        @wraps(view)
        def wrapper(request, *a, **kw):
            if not has_menu(request.user, key):
                raise PermissionDenied
            request.menu_key = key
            return view(request, *a, **kw)
        return wrapper
    return deco


def parties_of(user) -> list:
    """Käyttäjän toimijat (monta mahdollista); nykyinen kirjaava toimija ensin. Välimuistissa pyynnön ajan."""
    cached = getattr(user, "_parties", None)
    if cached is not None:
        return cached
    prof = getattr(user, "profile", None) if getattr(user, "is_authenticated", False) else None
    ps = list(prof.parties.all()) if prof else []
    if prof and prof.party and prof.party not in ps:
        ps.insert(0, prof.party)
    elif prof and prof.party:
        ps.sort(key=lambda p: p.id != prof.party_id)
    try:
        user._parties = ps
    except AttributeError:
        pass
    return ps


def party_of(user):
    """Nykyinen kirjaava toimija: profiilin toimija, jos se on käyttäjän omissa, muuten ensimmäinen oma."""
    ps = parties_of(user)
    return ps[0] if ps else None


def locations_of(user) -> list:
    """Käyttäjän sijainnit: annetut sijainnit; toimija, jolle ei ole annettu yhtään sijaintia, tuo kaikki omat sijaintinsa."""
    from .models import Location
    ps = parties_of(user)
    prof = getattr(user, "profile", None)
    chosen = list(prof.locations.select_related("party")) if prof else []
    chosen = [lo for lo in chosen if lo.party in ps]
    with_choice = {lo.party_id for lo in chosen}
    rest = Location.objects.filter(party__in=[p for p in ps if p.id not in with_choice]).select_related("party")
    return chosen + list(rest)


def sees_all(user) -> bool:
    if user.is_superuser:
        return True
    return user.groups.filter(role__sees_all=True, role__active=True).exists()


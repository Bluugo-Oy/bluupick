# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Käynnistyksen alustus: pääkäyttäjärooli oikeuksineen ja ensimmäinen pääkäyttäjä. Idempotentti, ei muuta olemassa olevaa."""
from django.conf import settings
from django.contrib.auth.models import Group, Permission, User

from .i18n import L
from .menu import ITEMS
from .models import Profile, Role

ADMIN_NAMES = L("Administrator", "Pääkäyttäjä", "Huvudanvändare", "Administrator")


def ensure_admin_role() -> Role:
    """Pääkäyttäjärooli: kaikki valikot, perustietojen ylläpito ja pääprosessin muokkaus."""
    role = Role.objects.filter(code="admin").select_related("group").first()
    if role is None:
        g, _ = Group.objects.get_or_create(name=ADMIN_NAMES["fi"])
        role = Role.objects.create(code="admin", group=g, names=ADMIN_NAMES, icon="fa-user-gear", color="#00bdf3", stage="",
                                   sees_all=True, order=0)
        g.permissions.set(Permission.objects.filter(content_type__app_label="core", codename__in=[f"menu_{m}" for m in ITEMS]))
    role.group.permissions.add(
        *Permission.objects.filter(content_type__app_label="core",
                                   codename__in=[f"{a}_{m}" for a in ("add", "change", "delete") for m in ("party", "tradeitem")]),
        *Permission.objects.filter(content_type__app_label="chain", codename="edit_main_process"))
    return role


def ensure_admin():
    """Ensimmäinen pääkäyttäjä admin, salasana BEPCIS_ADMIN_PASSWORD. Ei tee mitään, jos pääkäyttäjä on jo tai salasanaa ei ole annettu."""
    if not settings.ADMIN_PASSWORD or User.objects.filter(is_superuser=True).exists():
        return
    from django.contrib.auth.password_validation import validate_password
    validate_password(settings.ADMIN_PASSWORD)   # heikko BEPCIS_ADMIN_PASSWORD estää käynnistyksen
    u = User.objects.create_superuser("admin", password=settings.ADMIN_PASSWORD)
    u.groups.add(ensure_admin_role().group)
    Profile.objects.get_or_create(user=u)

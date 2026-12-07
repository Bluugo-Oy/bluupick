# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Alustus käynnistyksessä: pääkäyttäjärooli valikko-oikeuksineen ja ensimmäinen pääkäyttäjä (BEPCIS_ADMIN_PASSWORD).
Idempotentti: olemassa olevaa dataa ei muuteta eikä poisteta. Toimijat, tuotteet, roolit, käyttäjät ja prosessit luodaan
käyttöliittymässä tai tuodaan rajapinnasta."""
from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help = "Initialise Bluupick (administrator role and the first administrator)"

    def handle(self, *args, **opts):
        from core import setup
        with transaction.atomic():
            setup.ensure_admin_role()
            setup.ensure_admin()
        self.stdout.write("Bluupick ready.")

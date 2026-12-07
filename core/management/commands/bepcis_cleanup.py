# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Säilytysajan ylittäneet kuluttajaskannaukset ja AI-apurin keskustelulokit poistetaan (BEPCIS_RETENTION_MONTHS,
oletus 24 kk). Ajetaan käynnistyksessä (entrypoint) tai käsin. Jäljitystapahtumia ei koskaan poisteta."""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Delete consumer scans and AI chat logs older than the retention period"

    def handle(self, *args, **opts):
        from assistant.models import ChatLog
        from passport.models import Scan
        limit = timezone.now() - timedelta(days=30 * settings.RETENTION_MONTHS)
        n_scan, _ = Scan.objects.filter(created__lt=limit).delete()
        n_chat, _ = ChatLog.objects.filter(created__lt=limit).delete()
        self.stdout.write(f"Cleanup: {n_scan} scans and {n_chat} chat logs older than {settings.RETENTION_MONTHS} months removed.")

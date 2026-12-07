# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Marjapassi: kuluttajalle näytettävät osiot tuotteittain ja GS1 Digital Link -skannaukset."""
from django.db import models

from core.i18n import loc
from core.models import TradeItem

SECTIONS = ["origin", "journey", "map", "freshness", "quality", "producer", "verify", "recipe"]


class Passport(models.Model):
    item = models.OneToOneField(TradeItem, on_delete=models.CASCADE, related_name="passport")
    sections = models.JSONField(default=list)
    story = models.JSONField(default=dict, blank=True)
    tips = models.JSONField(default=dict, blank=True)
    published = models.BooleanField(default=True)
    accent = models.CharField(max_length=9, default="#c2185b")
    updated = models.DateTimeField(auto_now=True)

    @property
    def story_text(self):
        return loc(self.story)

    @property
    def tips_text(self):
        return loc(self.tips)


class Scan(models.Model):
    """Kuluttajan skannaus (GS1 Digital Link -resolveri). Ei henkilötietoja: vain kaupunki ja kieli."""
    created = models.DateTimeField(db_index=True)
    gtin = models.CharField(max_length=14, db_index=True)
    lot = models.CharField(max_length=40, blank=True, db_index=True)
    lang = models.CharField(max_length=5, blank=True)
    city = models.CharField(max_length=60, blank=True)
    source = models.CharField(max_length=10, default="qr")

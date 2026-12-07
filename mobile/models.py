# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Mobiilinäytöt: roolikohtaiset EPCIS-kirjausnäytöt, jotka rakennetaan raahaamalla kenttiä.

Näyttö = EPCIS-tapahtuman pohja (tyyppi, action, bizStep, disposition) + kentät.
Jokainen kenttätyyppi tietää, mihin EPCIS-tapahtuman osaan se kirjoittaa (mobile.fields).
Näytön voi sitoa prosessimallin vaiheeseen: silloin tapahtuman pohja, kirjaava toimija, tuotteet ja
vastaanottaja tulevat vaiheesta ja prosessista (mobile.steps), ja vaiheen tarkistusten vaatimat
erätiedot näkyvät rakentajassa.
"""
from django.db import models

from core.i18n import loc
from core.models import Role, safe_color


class Screen(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="screens")
    title = models.JSONField(default=dict)
    help = models.JSONField(default=dict, blank=True)
    icon = models.CharField(max_length=40, default="fa-qrcode")
    color = models.CharField(max_length=9, default="#00bdf3")
    event_type = models.CharField(max_length=24, default="ObjectEvent")
    action = models.CharField(max_length=8, default="OBSERVE")
    biz_step = models.CharField(max_length=40, default="receiving")
    disposition = models.CharField(max_length=40, blank=True)
    fields = models.JSONField(default=list)
    model_code = models.SlugField(max_length=60, blank=True)   # prosessimalli, johon näyttö on sidottu (tyhjä = ei sidottu)
    step_key = models.SlugField(max_length=40, blank=True)     # mallin vaihe
    order = models.PositiveSmallIntegerField(default=10)
    active = models.BooleanField(default=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["role__order", "order", "id"]

    def save(self, *a, **kw):
        self.color = safe_color(self.color, "#00bdf3")
        super().save(*a, **kw)

    def __str__(self):
        return self.label

    @property
    def label(self):
        return loc(self.title)

    @property
    def help_text(self):
        return loc(self.help)

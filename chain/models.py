# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Prosessimallit: pääprosessi ja toimijoiden sisäiset prosessit.

Pääprosessi (ProcessModel) kuvaa ketjun vaiheet ja tarkistukset sekä sen, mitkä toimijat ja tuotteet
kuuluvat prosessiin. Malli on käytössä heti tallennuksen jälkeen, erillistä sopimista tai hyväksyntää ei ole:
kun prosessiin lisätyn toimijan tuotteesta tulee EPCIS-sanoma, prosessi päivittyy automaattisesti. Jos tuote
tai toimija poistetaan prosessista, myöhemmin tuleva sanoma tallennetaan, mutta EPCIS-monitori kertoo, ettei
kohdetta löytynyt. Bluupick-rajapinta välittää mallin osallisille (chain.exchange), ei hyväksyntöjä.

Vaiheen tapahtumat tunnistetaan tapahtuman sisällöstä (vaiheen toimija, bizStep, tapahtumatyyppi),
ja järjestys tulee mallista, ei kirjausajasta.
"""
from django.conf import settings
from django.db import models

from core.i18n import loc
from core.models import TradeItem, safe_color

STEP_KINDS = ["origin", "transform", "logistics", "sale", "consumer", "other"]


class ProcessModel(models.Model):
    STATUS = [("active", "active"), ("retired", "inactive")]
    code = models.SlugField(max_length=60)
    version = models.PositiveIntegerField(default=1)
    name = models.JSONField(default=dict)
    description = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="active")
    items = models.ManyToManyField(TradeItem, blank=True, related_name="process_models",
                                   help_text="Products (GTIN) of the participating parties that belong to this process")
    participants = models.JSONField(default=list, blank=True)   # osallisten toimijoiden GLN:t
    origin = models.CharField(max_length=20, default="local")  # local / imported (toisesta Bluupick-järjestelmästä)
    updated = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["code", "-version"]
        unique_together = [("code", "version")]
        permissions = [("edit_main_process", "Edit process models")]

    def __str__(self):
        return self.label

    @property
    def label(self):
        return loc(self.name) or self.code

    @property
    def desc(self):
        return loc(self.description)

    @property
    def active(self):
        return self.status == "active"


class Step(models.Model):
    model = models.ForeignKey(ProcessModel, on_delete=models.CASCADE, related_name="steps")
    key = models.SlugField(max_length=40)
    order = models.PositiveSmallIntegerField(default=10)
    name = models.JSONField(default=dict)
    kind = models.CharField(max_length=12, default="other")
    icon = models.CharField(max_length=40, default="fa-circle")
    color = models.CharField(max_length=9, default="#3987e5")
    party = models.CharField(max_length=13, blank=True)        # vaiheen toimijan GLN (yksi toimija per vaihe)
    stages = models.JSONField(default=list, blank=True)        # vanha rajaus toimijan vaiheella (producer, packer, …)
    biz_steps = models.JSONField(default=list, blank=True)     # CBV bizStep
    next = models.JSONField(default=list, blank=True)          # seuraavien vaiheiden avaimet: tyhjä = järjestyksessä seuraava, monta = haara
    next_colors = models.JSONField(default=dict, blank=True)   # viivan väri seuraavaan vaiheeseen {avain: "#rrggbb"}: valinnaisen reitin korostus kuvissa
    event_types = models.JSONField(default=list, blank=True)   # tyhjä = kaikki
    required = models.BooleanField(default=True)
    consumer_visible = models.BooleanField(default=False)
    consumer_label = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["model", "order", "id"]
        unique_together = [("model", "key")]

    def save(self, *a, **kw):
        self.color = safe_color(self.color, "#3987e5")
        super().save(*a, **kw)

    def __str__(self):
        return self.label

    @property
    def label(self):
        return loc(self.name) or self.key


class Rule(models.Model):
    SEVERITY = [("warn", "warn"), ("fail", "fail")]
    model = models.ForeignKey(ProcessModel, on_delete=models.CASCADE, related_name="rules")
    key = models.SlugField(max_length=40)
    rule_type = models.CharField(max_length=30)
    params = models.JSONField(default=dict, blank=True)
    severity = models.CharField(max_length=4, choices=SEVERITY, default="warn")
    public = models.BooleanField(default=True)                 # näkyy kuluttajan marjapassissa
    order = models.PositiveSmallIntegerField(default=10)

    class Meta:
        ordering = ["model", "order", "id"]
        unique_together = [("model", "key")]

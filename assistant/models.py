# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.conf import settings
from django.db import models


class AiSettings(models.Model):
    """AI-apurin asetukset (yksi rivi). API-avain salataan SECRET_KEY:stä johdetulla avaimella."""
    model = models.CharField(max_length=60, default="claude-opus-5-5")
    key_enc = models.TextField(blank=True)
    effort = models.CharField(max_length=10, default="medium")
    enabled = models.BooleanField(default=True)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1, defaults={"model": settings.AI_MODEL})
        return obj


class ChatLog(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    question = models.TextField()
    answer = models.TextField(blank=True)
    tools = models.JSONField(default=list, blank=True)
    ok = models.BooleanField(default=True)
    page = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created"]

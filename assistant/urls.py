# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.urls import path

from . import views

app_name = "assistant"
urlpatterns = [
    path("", views.page, name="page"),
    path("ask/", views.ask, name="ask"),
    path("settings/", views.settings_page, name="settings_page"),
    path("settings/save/", views.settings_save, name="settings"),
]

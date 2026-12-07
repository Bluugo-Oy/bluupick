# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.urls import path

from . import views

app_name = "mobile"
urlpatterns = [
    path("", views.app, name="app"),
    path("app/", views.phone, name="phone"),
    path("acting/", views.acting, name="acting"),
    path("screen/<int:sid>/options/", views.options, name="options"),
    path("screen/<int:sid>/submit/", views.submit, name="submit"),
    path("builder/", views.builder, name="builder"),
    path("builder/new/", views.builder_new, name="builder_new"),
    path("builder/<int:sid>/save/", views.builder_save, name="builder_save"),
    path("builder/<int:sid>/delete/", views.builder_delete, name="builder_delete"),
]

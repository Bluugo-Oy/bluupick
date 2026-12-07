# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.urls import path

from . import views

app_name = "passport"
urlpatterns = [
    path("", views.passport_list, name="list"),
    path("<str:gtin>/", views.passport_detail, name="item"),
    path("<str:gtin>/<str:lot>/", views.passport_detail, name="detail"),
    path("<str:gtin>/<str:lot>/preview/", views.consumer_preview, name="preview"),
    path("<str:gtin>/<str:lot>/qr.svg", views.qr, name="qr"),
]

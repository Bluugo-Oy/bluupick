# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.contrib import admin
from django.urls import include, path

from passport import views as pv

urlpatterns = [
    path("", include("core.urls")),
    path("epcis/", include("epcis.urls")),
    path("passports/", include("passport.urls")),
    path("m/", include("mobile.urls")),
    path("ai/", include("assistant.urls")),
    path("process-models/", include("chain.urls")),
    path("i18n/", include("django.conf.urls.i18n")),
    path("django-admin/", admin.site.urls),
    # GS1 Digital Link -resolveri: kuluttajan skannaama URI avaa marjapassin
    path("01/<str:gtin>/10/<str:lot>", pv.resolve, name="dl_lot"),
    path("01/<str:gtin>/10/<str:lot>/", pv.resolve),
    path("01/<str:gtin>", pv.resolve, name="dl_gtin"),
    path("01/<str:gtin>/", pv.resolve),
]

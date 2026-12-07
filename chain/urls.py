# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.urls import path

from . import views

app_name = "chain"
urlpatterns = [
    path("", views.model_list, name="list"),
    path("new/", views.model_new, name="new"),
    path("<int:pk>/", views.model_edit, name="edit"),
    path("<int:pk>/save/", views.model_save, name="save"),
    path("<int:pk>/<str:action>/", views.model_action, name="action"),
]

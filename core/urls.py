# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import RedirectView

from . import masterdata, roles, views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.Login.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("theme/", views.theme, name="theme"),
    path("dashboard/", RedirectView.as_view(pattern_name="core:home"), name="dashboard"),
    path("parties/", views.parties, name="parties"),
    path("parties/new/", masterdata.party_edit, name="party_new"),
    path("parties/<int:pk>/", masterdata.party_edit, name="party_edit"),
    path("parties/<int:pk>/state/", masterdata.party_state, name="party_state"),
    path("parties/<int:pk>/delete/", masterdata.party_delete, name="party_delete"),
    path("locations/new/", masterdata.location_edit, name="location_new"),
    path("locations/<int:pk>/", masterdata.location_edit, name="location_edit"),
    path("locations/<int:pk>/state/", masterdata.location_state, name="location_state"),
    path("locations/<int:pk>/delete/", masterdata.location_delete, name="location_delete"),
    path("products/", views.products, name="products"),
    path("products/new/", masterdata.product_edit, name="product_new"),
    path("products/<int:pk>/", masterdata.product_edit, name="product_edit"),
    path("products/<int:pk>/state/", masterdata.product_state, name="product_state"),
    path("products/<int:pk>/delete/", masterdata.product_delete, name="product_delete"),
    path("roles/", views.roles, name="roles"),
    path("roles/new/", roles.role_edit, name="role_new"),
    path("roles/<int:pk>/edit/", roles.role_edit, name="role_edit"),
    path("roles/<int:pk>/state/", roles.role_state, name="role_state"),
    path("roles/<int:pk>/delete/", roles.role_delete, name="role_delete"),
    path("roles/<int:role_id>/all/", views.role_sees_all, name="role_sees_all"),
    path("roles/<int:role_id>/<str:key>/", views.role_toggle, name="role_toggle"),
    path("users/", views.users, name="users"),
    path("users/new/", views.user_new, name="user_new"),
    path("users/<int:pk>/", views.user_edit, name="user_edit"),
]

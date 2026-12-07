# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
from django.urls import path

from . import views

app_name = "epcis"
urlpatterns = [
    path("monitor/", views.monitor, name="monitor"),
    path("event/<int:pk>/", views.event_detail, name="event"),
    path("event/<int:pk>/process/", views.event_process, name="event_process"),
    path("event/<int:pk>/doc/", views.event_json, name="event_json"),
    path("event/<int:pk>/delete/", views.event_delete, name="event_delete"),
    path("processes/", views.processes, name="processes"),
    path("process/<str:gtin>/<str:lot>/", views.process, name="process"),
    path("process/<str:gtin>/<str:lot>/delete/", views.process_delete, name="process_delete"),
    path("process/<str:gtin>/<str:lot>/recall/", views.process_recall, name="process_recall"),
    path("capture/", views.capture_page, name="capture_page"),
    path("connections/", views.connections, name="connections"),
    # EPCIS 2.0 REST -rajapinta
    path("2.0/", views.api_root, name="api_root"),
    path("2.0/capture", views.api_capture, name="api_capture"),
    path("2.0/capture/<int:pk>", views.api_job, name="api_job"),
    path("2.0/events", views.api_events, name="api_events"),
    path("2.0/events/<str:eid>", views.api_event, name="api_event"),
    path("2.0/bluugo/hello", views.peer_hello, name="peer_hello"),
    path("2.0/bluugo/inbox", views.peer_inbox, name="peer_inbox"),
    path("2.0/bluugo/sync", views.peer_sync, name="peer_sync"),
    path("2.0/<str:kind>", views.api_vocab, name="api_vocab"),
]

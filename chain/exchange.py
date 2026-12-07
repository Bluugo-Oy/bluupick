# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Prosessimallin kirjoitus ja välitys Bluupick-järjestelmien välillä.

Sopimista ei ole: malli on käytössä heti tallennuksen jälkeen. Bluupick-rajapinta välittää omat mallit
osallisille toimijoille (epcis.peers). Vastaanottaja luo puuttuvan mallin ja päivittää aiemmin vastaanotetun,
mutta omaa (itse luotua) samannimistä mallia ei kirjoiteta yli: oma tieto on määräävä, kuten perustiedoissa.
"""
from __future__ import annotations

import re

from django.db import transaction
from django.utils.translation import gettext as _

from core.models import TradeItem

from . import engine
from .models import ProcessModel, Rule, Step

FORMAT = "bluugo-process-model/2"
FORMATS = (FORMAT, "bluugo-process-model/1")


class ExchangeError(Exception):
    pass


STEP_FIELDS = ("key", "name", "kind", "icon", "color", "party", "stages", "biz_steps", "event_types", "next", "next_colors", "required",
               "consumer_visible", "consumer_label")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
RULE_FIELDS = ("key", "rule_type", "params", "severity", "public")


def project(defn: dict) -> dict:
    """Mallin sisältö vakiomuodossa: samat kentät samassa järjestyksessä riippumatta lähteestä."""
    d = engine._norm(defn)
    return {"code": d.get("code"), "name": d.get("name") or {},
            "description": d.get("description") or {}, "items": sorted(d.get("items") or []),
            "participants": sorted(d.get("participants") or []),
            "steps": [{k: s.get(k) for k in STEP_FIELDS} for s in d["steps"]],
            "rules": [{k: r.get(k) for k in RULE_FIELDS} for r in d["rules"]]}


def export(m: ProcessModel) -> dict:
    return {"format": FORMAT, "definition": project(engine.definition(m)), "active": m.status == "active"}


def write(m: ProcessModel, defn: dict):
    """Kirjoita sanakirjamuotoinen malli tietokantaan (vaiheet ja säännöt korvataan)."""
    m.name = defn.get("name") or {}
    m.description = defn.get("description") or {}
    # vaiheen toimija on aina prosessin osallinen
    parts = list(defn.get("participants") or [])
    m.participants = parts + [g for g in dict.fromkeys(s.get("party") for s in defn.get("steps") or []) if g and g not in parts]
    m.save()
    m.items.set(TradeItem.objects.filter(gtin__in=defn.get("items") or []))
    m.steps.all().delete()
    m.rules.all().delete()
    keys = set()
    all_keys = {s.get("key") or f"s{i + 1}" for i, s in enumerate(defn.get("steps") or [])}
    for i, s in enumerate(defn.get("steps") or []):
        key = s.get("key") or f"s{i + 1}"
        if key in keys:
            raise ExchangeError(_("Two steps have the same key: %(k)s") % {"k": key})
        keys.add(key)
        Step.objects.create(model=m, key=key, order=(i + 1) * 10, name=s.get("name") or {}, kind=s.get("kind") or "other",
                            icon=s.get("icon") or "fa-circle", color=s.get("color") or "#3987e5", party=(s.get("party") or "")[:13],
                            stages=[] if s.get("party") else (s.get("stages") or []),
                            biz_steps=s.get("biz_steps") or [], event_types=s.get("event_types") or [],
                            next=[k for k in dict.fromkeys(s.get("next") or []) if isinstance(k, str) and k in all_keys and k != key],
                            next_colors={k: v.lower() for k, v in (s.get("next_colors") or {}).items() if isinstance(v, str) and _HEX.match(v)
                                         and k in all_keys and k != key} if isinstance(s.get("next_colors"), dict) else {},
                            required=s.get("required", True), consumer_visible=s.get("consumer_visible", False),
                            consumer_label=s.get("consumer_label") or {})
    rkeys = set()
    for i, r in enumerate(defn.get("rules") or []):
        key = r.get("key") or f"r{i + 1}"
        if key in rkeys:
            raise ExchangeError(_("Two checks have the same key: %(k)s") % {"k": key})
        rkeys.add(key)
        Rule.objects.create(model=m, key=key, order=(i + 1) * 10, rule_type=r.get("rule_type") or "", params=r.get("params") if isinstance(r.get("params"), dict) else {},
                            severity=r.get("severity") if r.get("severity") in ("warn", "fail") else "warn",
                            public=bool(r.get("public", True)))


def current(code: str) -> ProcessModel | None:
    return ProcessModel.objects.filter(code=code).order_by("-version").first()


@transaction.atomic
def import_doc(data: dict, user=None) -> tuple[ProcessModel | None, str]:
    """Toisesta järjestelmästä tullut malli. Palauttaa (malli, created / updated / kept)."""
    if not isinstance(data, dict) or data.get("format") not in FORMATS or not isinstance(data.get("definition"), dict):
        raise ExchangeError(_("The file is not a Bluugo process model."))
    defn = dict(data["definition"])
    code = defn.get("code")
    if not code:
        raise ExchangeError(_("The file is not a Bluugo process model."))
    defn["steps"] = [{**st, "key": st.get("key") or f"s{i + 1}"} for i, st in enumerate(defn.get("steps") or [])]
    defn["rules"] = [{**r, "key": r.get("key") or f"r{i + 1}"} for i, r in enumerate(defn.get("rules") or [])]
    # vanha muoto (/1): luonnos ei ollut vielä käytössä, ehdotettu ja sovittu ovat
    active = data.get("active", data.get("status") in ("proposed", "agreed"))
    m = current(code)
    if m is not None and m.origin == "local":
        return m, "kept"
    what = "updated" if m else "created"
    if m is None:
        m = ProcessModel(code=code, version=1, origin="imported", updated_by=user)
    m.status = "active" if active else "retired"
    write(m, defn)
    return m, what

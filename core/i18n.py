# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Monikielinen sisältö: tietokannan tekstit ovat sanakirjoja {"fi","en","sv","de"}."""
from django.utils.translation import get_language

LANGS = ("fi", "en", "sv", "de")


def lang() -> str:
    code = (get_language() or "fi")[:2]
    return code if code in LANGS else "fi"


def loc(value, language: str | None = None) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        lg = language or lang()
        return value.get(lg) or value.get("en") or value.get("fi") or next(iter(value.values()), "")
    return str(value)


def L(en: str, fi: str, sv: str, de: str) -> dict:
    """Neljän kielen teksti; jokainen kieli on pakollinen."""
    assert en and fi and sv and de, (en, fi, sv, de)
    return {"en": en, "fi": fi, "sv": sv, "de": de}

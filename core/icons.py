# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Käyttöliittymän ikonit ikonivalitsimiin (prosessin vaihe, mobiilinäyttö)."""
import functools
import re

from django.conf import settings


@functools.lru_cache(maxsize=1)
def icon_names() -> list:
    """Kaikki ikonit, joille static/css/icons.css antaa kuvan."""
    css = (settings.BASE_DIR / "static" / "css" / "icons.css").read_text(encoding="utf-8")
    return sorted(set(re.findall(r"\.(fa-[a-z0-9-]+):before", css)))

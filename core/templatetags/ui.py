# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import html
import json
import re

from django import template
from django.utils.safestring import mark_safe

from core import cbv, gs1
from core.i18n import loc as _loc

register = template.Library()


@register.simple_tag
def icon(name, cls=""):
    style = "fa-regular" if name.startswith("far-") else "fa-solid"
    name = name.replace("far-", "fa-")
    return mark_safe(f'<i class="{style} {html.escape(name)} {html.escape(cls)}" aria-hidden="true"></i>')


@register.filter
def loc(value):
    return _loc(value)


@register.filter
def hri(uri):
    return gs1.hri(uri or "")


@register.filter
def gtin_of(uri):
    return gs1.gtin_of(uri or "") or ""


@register.filter
def lot_of(uri):
    return gs1.lot_of(uri or "") or ""


@register.filter
def bizstep(term):
    return cbv.label(cbv.BIZ_STEPS, term)


@register.filter
def disposition(term):
    return cbv.label(cbv.DISPOSITIONS, term)


@register.filter
def evtype(term):
    return cbv.label(cbv.EVENT_TYPES, term)


@register.filter
def bttype(term):
    return cbv.label(cbv.BIZ_TX_TYPES, term)


@register.filter
def stage(key):
    return cbv.STAGE_INFO.get(key, {"key": key, "label": key, "icon": "fa-circle", "color": "#888"})


@register.filter
def num(value, digits=0):
    """Luku suomalaisittain: välilyönti tuhaterottimena."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value if value not in (None, "") else "–"
    s = f"{v:,.{int(digits)}f}".replace(",", "\u202f")
    return s.replace(".", ",") if int(digits) else s


@register.filter
def get(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


_TOK = re.compile(r'("(?:\\.|[^"\\])*")(\s*:)?|\b(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b|\b(true|false|null)\b')


@register.filter
def jsonhl(obj):
    """Sisennetty ja väritetty JSON näytettäväksi <pre class=json>."""
    text = json.dumps(obj, indent=2, ensure_ascii=False) if not isinstance(obj, str) else obj
    out, pos = [], 0
    for m in _TOK.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        if m.group(1):
            cls = "k" if m.group(2) else "s"
            out.append(f'<span class="{cls}">{html.escape(m.group(1))}</span>{m.group(2) or ""}')
        elif m.group(3):
            out.append(f'<span class="n">{m.group(3)}</span>')
        else:
            out.append(f'<span class="b">{m.group(4)}</span>')
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return mark_safe("".join(out))


@register.filter
def describe(event):
    from epcis.present import describe as d
    return d(event)


@register.filter
def pretty(v):
    """ILMD-arvo luettavaksi: listat ja sanakirjat pilkuin eroteltuna."""
    if isinstance(v, list):
        return ", ".join(pretty(x) for x in v)
    if isinstance(v, dict):
        return " ".join(str(x) for x in v.values())
    return v

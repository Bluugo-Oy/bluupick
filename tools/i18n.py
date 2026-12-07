#!/usr/bin/env python3
# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Käännösten poiminta ja käännös ilman gettext-työkaluja.

  python3 tools/i18n.py --list     # tulosta kaikki käännettävät tekstit (msgid)
  python3 tools/i18n.py --check    # kaadu, jos jokin teksti puuttuu fi/sv/de-käännöksistä
  python3 tools/i18n.py            # kirjoita locale/<kieli>/LC_MESSAGES/django.po ja .mo

Lähdekieli on englanti. Käännökset ovat tiedostossa tools/translations.py (EN -> FI, SV, DE).
"""
from __future__ import annotations

import ast
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
LANGS = ("fi", "sv", "de")

T_TAG = re.compile(r"""\{%\s*translate\s+(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")
T_UNDERSCORE = re.compile(r"""\b_\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*\)""")
BLOCK = re.compile(r"\{%\s*blocktranslate([^%]*)%\}(.*?)\{%\s*endblocktranslate\s*%\}", re.S)
PY_CALL = re.compile(r"""\b(?:_|_l|N_|gettext|gettext_lazy|gettext_noop)\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")


def _unescape(s: str) -> str:
    try:
        return ast.literal_eval('"' + s.replace('"', '\\"') + '"') if "\\" in s else s
    except (ValueError, SyntaxError):
        return s


def _var(m):
    return "%(" + m.group(1).split("|")[0].strip() + ")s"


def extract() -> dict:
    """Palauttaa {msgid: None} tai {(singular, plural): None} ja lähdetiedostot."""
    out: dict = {}
    for p in sorted(ROOT.rglob("*.html")):
        if "data" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8")
        for m in T_TAG.finditer(txt):
            out.setdefault(_unescape(m.group(1) or m.group(2)), set()).add(p.name)
        for m in T_UNDERSCORE.finditer(txt):
            out.setdefault(_unescape(m.group(1) or m.group(2)), set()).add(p.name)
        for m in BLOCK.finditer(txt):
            body = m.group(2)
            if "{% plural %}" in body:
                a, b = body.split("{% plural %}")
                key = (re.sub(r"\{\{\s*([^}]+?)\s*\}\}", _var, a).strip(), re.sub(r"\{\{\s*([^}]+?)\s*\}\}", _var, b).strip())
            else:
                key = re.sub(r"\{\{\s*([^}]+?)\s*\}\}", _var, body).strip()
            out.setdefault(key, set()).add(p.name)
    for p in sorted(ROOT.rglob("*.py")):
        if any(x in p.parts for x in ("data", "migrations", "tools")) or "testdata" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8")
        for m in PY_CALL.finditer(txt):
            out.setdefault(_unescape(m.group(1) or m.group(2)), set()).add(p.name)
    out.pop("", None)
    return out


def po_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def write_mo(path: Path, entries: list[tuple[str, str]]):
    """GNU .mo -tiedosto (avaimet lajiteltuna)."""
    entries = sorted(entries, key=lambda e: e[0].encode("utf-8"))
    ids = b""
    strs = b""
    offs = []
    for k, v in entries:
        kb, vb = k.encode("utf-8"), v.encode("utf-8")
        offs.append((len(ids), len(kb), len(strs), len(vb)))
        ids += kb + b"\0"
        strs += vb + b"\0"
    n = len(entries)
    keystart = 7 * 4 + 16 * n
    valuestart = keystart + len(ids)
    koffsets, voffsets = [], []
    for o1, l1, o2, l2 in offs:
        koffsets += [l1, o1 + keystart]
        voffsets += [l2, o2 + valuestart]
    out = struct.pack("Iiiiiii", 0x950412de, 0, n, 7 * 4, 7 * 4 + n * 8, 0, 0)
    out += struct.pack(f"{len(koffsets)}i", *koffsets) + struct.pack(f"{len(voffsets)}i", *voffsets) + ids + strs
    path.write_bytes(out)


def build(check_only=False):
    from translations import T
    found = extract()
    missing = [k for k in found if k not in T or any(not v for v in T[k])]
    if missing:
        print(f"{len(missing)} untranslated:")
        for k in missing:
            print("  ", repr(k), sorted(found[k])[:3])
        if check_only:
            sys.exit(1)
    unused = [k for k in T if k not in found]
    if check_only:
        print(f"OK: {len(found)} strings translated into {', '.join(LANGS)}; {len(unused)} unused catalog entries.")
        return
    for i, lg in enumerate(LANGS):
        d = ROOT / "locale" / lg / "LC_MESSAGES"
        d.mkdir(parents=True, exist_ok=True)
        header = ("Content-Type: text/plain; charset=UTF-8\nContent-Transfer-Encoding: 8bit\n"
                  f"Language: {lg}\nPlural-Forms: nplurals=2; plural=(n != 1);\n")
        po = ['msgid ""', 'msgstr ""'] + [f'"{po_escape(line)}\\n"' for line in header.strip().split("\n")] + [""]
        mo = [("", header)]
        for k in sorted(found, key=lambda x: x if isinstance(x, str) else x[0]):
            if k not in T:
                continue
            v = T[k][i]
            if isinstance(k, tuple):
                po += [f'msgid "{po_escape(k[0])}"', f'msgid_plural "{po_escape(k[1])}"',
                       f'msgstr[0] "{po_escape(v[0])}"', f'msgstr[1] "{po_escape(v[1])}"', ""]
                mo.append((k[0] + "\0" + k[1], v[0] + "\0" + v[1]))
            else:
                po += [f'msgid "{po_escape(k)}"', f'msgstr "{po_escape(v)}"', ""]
                mo.append((k, v))
        (d / "django.po").write_text("\n".join(po), encoding="utf-8")
        write_mo(d / "django.mo", mo)
    print(f"Wrote {len(found)} strings × {len(LANGS)} languages.")


if __name__ == "__main__":
    if "--list" in sys.argv:
        for k in extract():
            print(repr(k))
    else:
        build("--check" in sys.argv)

# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""GS1-tunnisteet: tarkistenumerot, GTIN/GLN/SSCC, EPC URN <-> GS1 Digital Link.

EPCIS 2.0 hyväksyy tunnisteet sekä EPC URN -muodossa (urn:epc:id:sscc:...) että
GS1 Digital Link -URI:na (https://id.gs1.org/00/...). Järjestelmä tallentaa ja
indeksoi kaiken Digital Link -muodossa, koska se on sama URI, jonka kuluttaja
skannaa pakkauksen 2D-koodista. URN-muotoon tarvitaan yrityksen GS1-etuliitteen
(GCP) pituus; se haetaan toimijarekisteristä ja oletus on 7 numeroa.
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote

DL_BASE = "https://id.gs1.org"


def check_digit(body: str) -> str:
    """GS1-tarkistenumero (modulo 10, painot 3/1 oikealta)."""
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return str((10 - total % 10) % 10)


def with_check(body: str) -> str:
    return body + check_digit(body)


def valid(code: str, length: int | None = None) -> bool:
    if not code or not code.isdigit():
        return False
    if length and len(code) != length:
        return False
    return check_digit(code[:-1]) == code[-1]


def gtin14(gtin: str) -> str:
    gtin = (gtin or "").strip()
    return gtin.zfill(14) if gtin.isdigit() else gtin


def case_gtin(consumer_gtin13: str, indicator: str = "1") -> str:
    """Ltk-tason GTIN-14: pakkaustasonumero + kuluttajayksikön 12 ensimmäistä numeroa."""
    return with_check(indicator + gtin14(consumer_gtin13)[1:13])


def sscc(gcp: str, serial_ref: int, extension: str = "3") -> str:
    """SSCC = laajennusnumero + GCP + sarjaviite (yhteensä 17) + tarkiste."""
    ref_len = 16 - len(gcp)
    return with_check(extension + gcp + str(serial_ref).zfill(ref_len)[-ref_len:])


def gln(gcp: str, location_ref: int) -> str:
    ref_len = 12 - len(gcp)
    return with_check(gcp + str(location_ref).zfill(ref_len))


# ------------------------------------------------------------------ Digital Link
def dl_sscc(code: str) -> str:
    return f"{DL_BASE}/00/{code}"


def dl_sgtin(gtin: str, serial: str) -> str:
    return f"{DL_BASE}/01/{gtin14(gtin)}/21/{quote(str(serial), safe='')}"


def dl_lgtin(gtin: str, lot: str) -> str:
    return f"{DL_BASE}/01/{gtin14(gtin)}/10/{quote(str(lot), safe='')}"


def dl_gtin(gtin: str) -> str:
    return f"{DL_BASE}/01/{gtin14(gtin)}"


def dl_sgln(gln_code: str, ext: str | None = None) -> str:
    return f"{DL_BASE}/414/{gln_code}" + (f"/254/{quote(str(ext), safe='')}" if ext not in (None, "", "0") else "")


def dl_pgln(gln_code: str) -> str:
    return f"{DL_BASE}/417/{gln_code}"


_DL_RE = re.compile(r"^https?://[^/]+((?:/\d{2,4}/[^/?#]+)+)")


def parse_dl(uri: str) -> dict:
    """Pura Digital Link -URI sovellustunnisteiksi: {'01': '...', '10': '...'}"""
    m = _DL_RE.match(uri or "")
    if not m:
        return {}
    parts = m.group(1).strip("/").split("/")
    out = {}
    for i in range(0, len(parts) - 1, 2):
        out[parts[i]] = unquote(parts[i + 1])
    return out


# ------------------------------------------------------------------ EPC URN
_PREFIX_LEN: dict[str, int] = {}


def register_prefix(gcp: str) -> None:
    if gcp:
        _PREFIX_LEN[gcp] = len(gcp)


def _load_prefixes():
    try:
        from core.models import Party
        for g in Party.objects.exclude(gcp="").values_list("gcp", flat=True):
            register_prefix(g)
    except Exception:  # noqa: BLE001 – ennen migraatiota taulua ei ole
        pass


def gcp_length(code: str, default: int = 7) -> int:
    """Etsi tunnisteen yritysetuliitteen pituus rekisteröidyistä etuliitteistä."""
    if not _PREFIX_LEN:
        _load_prefixes()
    best = 0
    for gcp in _PREFIX_LEN:
        if code.startswith(gcp) and len(gcp) > best:
            best = len(gcp)
    return best or default


def urn_to_dl(uri: str) -> str:
    """EPC URN -> GS1 Digital Link. Muut URI:t palautetaan sellaisenaan."""
    if not uri or not uri.startswith("urn:epc:"):
        return uri
    try:
        kind, body = uri.split(":")[3], uri.split(":", 4)[4]
        if kind == "sscc":
            gcp, ref = body.split(".")
            return dl_sscc(with_check(ref[0] + gcp + ref[1:]))
        if kind in ("sgtin", "lgtin"):
            gcp, item, last = body.split(".", 2)
            g = with_check(item[0] + gcp + item[1:])
            return dl_sgtin(g, unquote(last)) if kind == "sgtin" else dl_lgtin(g, unquote(last))
        if kind == "idpat" or kind == "sgtin" and "*" in body:
            return uri
        if kind == "sgln":
            gcp, loc, ext = body.split(".", 2)
            return dl_sgln(with_check(gcp + loc), ext)
        if kind == "pgln":
            gcp, ref = body.split(".")
            return dl_pgln(with_check(gcp + ref))
    except (ValueError, IndexError):
        return uri
    return uri


def dl_to_urn(uri: str) -> str:
    """GS1 Digital Link -> EPC URN (XML-vientiä ja vanhoja EPCIS 1.2 -järjestelmiä varten)."""
    ai = parse_dl(uri)
    if not ai:
        return uri
    if "00" in ai:
        c = ai["00"]
        n = gcp_length(c[1:])
        return f"urn:epc:id:sscc:{c[1:1 + n]}.{c[0]}{c[1 + n:17]}"
    if "01" in ai:
        g = gtin14(ai["01"])
        n = gcp_length(g[1:])
        gcp, item = g[1:1 + n], g[0] + g[1 + n:13]
        if "21" in ai:
            return f"urn:epc:id:sgtin:{gcp}.{item}.{quote(ai['21'], safe='')}"
        if "10" in ai:
            return f"urn:epc:class:lgtin:{gcp}.{item}.{quote(ai['10'], safe='')}"
        return f"urn:epc:idpat:sgtin:{gcp}.{item}.*"
    if "414" in ai:
        c = ai["414"]
        n = gcp_length(c)
        return f"urn:epc:id:sgln:{c[:n]}.{c[n:12]}.{ai.get('254', '0')}"
    if "417" in ai:
        c = ai["417"]
        n = gcp_length(c)
        return f"urn:epc:id:pgln:{c[:n]}.{c[n:12]}"
    return uri


def normalize(uri: str) -> str:
    """Yhtenäinen indeksiavain: Digital Link, GTIN aina 14-numeroisena, perusdomain id.gs1.org."""
    if not uri:
        return uri
    uri = uri.strip()
    if uri.startswith("urn:epc:"):
        uri = urn_to_dl(uri)
    ai = parse_dl(uri)
    if not ai:
        return uri
    if "00" in ai:
        return dl_sscc(ai["00"])
    if "01" in ai:
        if "21" in ai:
            return dl_sgtin(ai["01"], ai["21"])
        if "10" in ai:
            return dl_lgtin(ai["01"], ai["10"])
        return dl_gtin(ai["01"])
    if "414" in ai:
        return dl_sgln(ai["414"], ai.get("254"))
    if "417" in ai:
        return dl_pgln(ai["417"])
    return uri


def kind_of(uri: str) -> str:
    """sscc / sgtin / lgtin / gtin / sgln / pgln / other"""
    ai = parse_dl(normalize(uri))
    if "00" in ai:
        return "sscc"
    if "01" in ai:
        return "sgtin" if "21" in ai else ("lgtin" if "10" in ai else "gtin")
    if "414" in ai:
        return "sgln"
    if "417" in ai:
        return "pgln"
    return "other"


def hri(uri: str) -> str:
    """Ihmisluettava GS1-elementtijono: (01)06430100000012(10)P-0712."""
    ai = parse_dl(normalize(uri))
    if not ai:
        return uri or ""
    order = ["00", "01", "10", "21", "414", "254", "417"]
    return "".join(f"({k}){ai[k]}" for k in order if k in ai)


def gtin_of(uri: str) -> str | None:
    return parse_dl(normalize(uri)).get("01")


def lot_of(uri: str) -> str | None:
    return parse_dl(normalize(uri)).get("10")


def gln_of(uri: str) -> str | None:
    ai = parse_dl(normalize(uri))
    return ai.get("414") or ai.get("417")


def validate_uri(uri: str) -> str | None:
    """Palauta virheteksti tai None. Tarkistaa GS1-avainten pituuden ja tarkisteen."""
    n = normalize(uri)
    ai = parse_dl(n)
    if not ai:
        if uri.startswith("urn:") or uri.startswith("http"):
            return None  # muu URI (esim. oma tunniste) on EPCIS:ssä sallittu
        return f"not a URI: {uri}"
    if "00" in ai and not valid(ai["00"], 18):
        return f"SSCC check digit or length invalid: {ai['00']}"
    if "01" in ai and not valid(gtin14(ai["01"]), 14):
        return f"GTIN check digit invalid: {ai['01']}"
    for k in ("414", "417"):
        if k in ai and not valid(ai[k], 13):
            return f"GLN check digit invalid: {ai[k]}"
    return None


def parse_scan(text: str) -> dict:
    """Skannatun koodin tulkinta: Digital Link -URL, HRI '(00)...' tai pelkkä GS1-128/DataMatrix-jono."""
    t = (text or "").strip()
    if t.startswith("http"):
        return parse_dl(t)
    if t.startswith("("):
        return {m.group(1): m.group(2) for m in re.finditer(r"\((\d{2,4})\)([^(]+)", t)}
    t = t.replace("\x1d", "|")
    if t.isdigit() and len(t) == 18:
        return {"00": t}
    if t.isdigit() and len(t) in (8, 12, 13, 14):
        return {"01": gtin14(t)}
    out, i = {}, 0
    fixed = {"00": 18, "01": 14, "11": 6, "13": 6, "15": 6, "17": 6, "414": 13, "417": 13}
    while i < len(t):
        for ln in (2, 3):
            k = t[i:i + ln]
            if k in fixed:
                out[k] = t[i + ln:i + ln + fixed[k]]
                i += ln + fixed[k]
                break
            if k in ("10", "21", "254"):
                end = t.find("|", i)
                end = len(t) if end < 0 else end
                out[k] = t[i + ln:end]
                i = end + 1
                break
        else:
            break
    return out

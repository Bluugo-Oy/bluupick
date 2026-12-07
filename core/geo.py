# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Sijainnin geoalue (esim. peltolohko): jäsennys, tarkistus ja keskipiste.

Alue tallennetaan GeoJSON-geometriana (RFC 7946: koordinaatit järjestyksessä pituus, leveys).
Käyttäjä voi antaa alueen piirtämällä kartalle tai kirjoittamalla kenttään joko GeoJSONin
(Polygon, MultiPolygon, Feature tai FeatureCollection) tai koordinaattiparit "leveys, pituus"
riveittäin tai puolipisteellä erotettuina.
"""
from __future__ import annotations

import json
import re

from django.utils.translation import gettext as _

MAX_POINTS = 5000
MAX_TEXT = 200_000


class AreaError(ValueError):
    pass


def _ring(points) -> list:
    """Suljettu rengas [[lon, lat], ...]; vähintään kolme eri pistettä, koordinaatit sallituissa rajoissa."""
    ring = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise AreaError(_("A point of the area is not a coordinate pair."))
        try:
            lon, lat = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            raise AreaError(_("A point of the area is not a coordinate pair."))
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise AreaError(_("A coordinate is outside the allowed range (latitude −90…90, longitude −180…180)."))
        ring.append([round(lon, 7), round(lat, 7)])
    if len({tuple(p) for p in ring}) < 3:
        raise AreaError(_("An area needs at least three different points."))
    if ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    return ring


def _polygons(g) -> list:
    """GeoJSON-objektista lista monikulmioita (kukin = lista renkaita)."""
    if not isinstance(g, dict):
        raise AreaError(_("The area is not valid GeoJSON."))
    t = g.get("type")
    if t == "FeatureCollection":
        return [p for f in g.get("features") or [] for p in _polygons(f)]
    if t == "Feature":
        return _polygons(g.get("geometry"))
    if t == "Polygon":
        return [[_ring(r) for r in g.get("coordinates") or []]]
    if t == "MultiPolygon":
        return [[_ring(r) for r in poly] for poly in g.get("coordinates") or []]
    raise AreaError(_("The area must be a polygon (GeoJSON Polygon or MultiPolygon)."))


_NUM = r"-?\d+(?:[.,]\d+)?"
_PAIR = re.compile(rf"^\s*({_NUM})\s*[,;\s]\s*({_NUM})\s*$")


def _pairs(text: str) -> list:
    """Koordinaattiparit "leveys, pituus" riveittäin tai puolipisteillä erotettuina -> [[lon, lat], ...]."""
    pts = []
    for part in re.split(r"[\n;]+", text):
        if not part.strip():
            continue
        m = _PAIR.match(part)
        if not m:
            raise AreaError(_("Write the area as GeoJSON or as coordinate pairs “latitude, longitude”, one point per line."))
        lat, lon = (float(x.replace(",", ".")) for x in m.groups())
        pts.append([lon, lat])
    return pts


def parse_area(text: str) -> dict | None:
    """Tekstikentän sisältö GeoJSON-geometriaksi; tyhjä -> None. Virheestä AreaError."""
    text = (text or "").strip()
    if not text:
        return None
    if len(text) > MAX_TEXT:
        raise AreaError(_("The area is too large."))
    if text[0] in "{[":
        try:
            data = json.loads(text)
        except ValueError:
            raise AreaError(_("The area is not valid GeoJSON."))
        polys = _polygons(data) if isinstance(data, dict) else [[_ring(data)]]
    else:
        polys = [[_ring(_pairs(text))]]
    if not polys:
        raise AreaError(_("The area must be a polygon (GeoJSON Polygon or MultiPolygon)."))
    if sum(len(r) for p in polys for r in p) > MAX_POINTS:
        raise AreaError(_("The area is too large."))
    return {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}


def to_text(area: dict | None) -> str:
    return json.dumps(area, separators=(",", ":")) if area else ""


def centroid(area: dict | None):
    """Ulkorenkaiden pisteiden keskiarvo (lat, lon) – riittää sijainnin karttapisteeksi."""
    if not area:
        return None
    polys = [area["coordinates"]] if area.get("type") == "Polygon" else area.get("coordinates") or []
    pts = [pt for poly in polys for pt in poly[0][:-1]]
    if not pts:
        return None
    return round(sum(p[1] for p in pts) / len(pts), 6), round(sum(p[0] for p in pts) / len(pts), 6)

/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Sijainnin geoalue: piirto kartalle (Leaflet) tai kirjoitus tekstikenttään (GeoJSON tai "leveys, pituus" -rivit).
 * Kenttä ja kartta pysyvät samassa tilassa: piirto kirjoittaa GeoJSONin kenttään, kenttään kirjoitettu alue piirtyy kartalle. */
(function () {
  const C = JSON.parse(document.getElementById("area-cfg").textContent);
  const T = C.t;
  const ta = document.getElementById("f-area");
  const info = document.getElementById("area-info");
  const wrap = document.getElementById("area-map-wrap");
  let pts = [];          // muokattava ulkorengas [[lat, lng], ...] ilman sulkevaa pistettä
  let others = [];       // MultiPolygonin muut osat (näytetään, ei muokata)
  let map = null, layer = null;

  // ---------------------------------------------------------- tekstikenttä <-> pisteet
  function parse(text) {
    text = (text || "").trim();
    if (!text) return { polys: [] };
    if (text[0] === "{" || text[0] === "[") {
      let g;
      try { g = JSON.parse(text); } catch (e) { return null; }
      const polys = [];
      const walk = (o) => {
        if (Array.isArray(o)) { polys.push([o]); return; }
        if (!o || typeof o !== "object") return;
        if (o.type === "FeatureCollection") (o.features || []).forEach(walk);
        else if (o.type === "Feature") walk(o.geometry);
        else if (o.type === "Polygon") polys.push(o.coordinates || []);
        else if (o.type === "MultiPolygon") (o.coordinates || []).forEach((p) => polys.push(p));
      };
      walk(g);
      const ok = polys.length && polys.every((p) => p.length && p[0].every((c) => Array.isArray(c) && isFinite(c[0]) && isFinite(c[1])));
      if (!ok) return null;
      return { polys: polys.map((p) => strip(p[0].map((c) => [+c[1], +c[0]]))) };   // GeoJSON: [pituus, leveys]
    }
    const ring = [];
    for (const part of text.split(/[\n;]+/)) {
      if (!part.trim()) continue;
      const m = part.match(/^\s*(-?\d+(?:[.,]\d+)?)\s*[,\s]\s*(-?\d+(?:[.,]\d+)?)\s*$/);
      if (!m) return null;
      ring.push([+m[1].replace(",", "."), +m[2].replace(",", ".")]);
    }
    return { polys: [strip(ring)] };
  }
  function strip(r) {
    if (r.length > 1 && r[0][0] === r[r.length - 1][0] && r[0][1] === r[r.length - 1][1]) r = r.slice(0, -1);
    return r;
  }
  const round = (x) => Math.round(x * 1e7) / 1e7;
  function geojson() {
    const polys = [pts, ...others].filter((r) => r.length >= 3).map((r) => [[...r, r[0]].map((p) => [round(p[1]), round(p[0])])]);
    if (!polys.length) return "";
    return JSON.stringify(polys.length === 1 ? { type: "Polygon", coordinates: polys[0] } : { type: "MultiPolygon", coordinates: polys });
  }

  // likimääräinen pinta-ala hehtaareina (tasoprojektio alueen leveysasteella riittää peltolohkolle)
  function hectares(r) {
    if (r.length < 3) return 0;
    const lat0 = r.reduce((s, p) => s + p[0], 0) / r.length * Math.PI / 180;
    const R = 6371008.8, k = Math.PI / 180;
    let a = 0;
    for (let i = 0; i < r.length; i++) {
      const [y1, x1] = r[i], [y2, x2] = r[(i + 1) % r.length];
      a += (x1 * k * R * Math.cos(lat0)) * (y2 * k * R) - (x2 * k * R * Math.cos(lat0)) * (y1 * k * R);
    }
    return Math.abs(a) / 2 / 10000;
  }
  function showInfo(bad) {
    if (bad) { info.textContent = T.invalid; info.classList.add("st-warn"); return; }
    info.classList.remove("st-warn");
    const all = [pts, ...others].filter((r) => r.length >= 3);
    if (!all.length) { info.textContent = pts.length ? `${pts.length} ${T.corners}` : T.none; return; }
    const ha = all.reduce((s, r) => s + hectares(r), 0);
    info.textContent = `${all.reduce((s, r) => s + r.length, 0)} ${T.corners} · ${ha.toLocaleString(document.documentElement.lang || undefined, { maximumFractionDigits: 2 })} ha`;
  }

  // ---------------------------------------------------------- kartta
  function draw() {
    if (!map) return;
    layer.clearLayers();
    others.forEach((r) => L.polygon(r, { color: "#00bdf3", weight: 2, fillOpacity: 0.12, dashArray: "4 4" }).addTo(layer));
    if (pts.length >= 2) L.polygon(pts, { color: "#00bdf3", weight: 2, fillOpacity: 0.2 }).addTo(layer);
    pts.forEach((p, i) => {
      const m = L.marker(p, { draggable: true, icon: L.divIcon({ className: "area-pt", iconSize: [12, 12] }) }).addTo(layer);
      m.on("drag", (e) => { pts[i] = [e.latlng.lat, e.latlng.lng]; sync(false); });
      m.on("dragend", () => draw());
    });
  }
  function centre() {
    const all = [pts, ...others].flat();
    if (all.length) return { bounds: L.latLngBounds(all) };
    const lat = parseFloat(String(document.getElementById("f-lat").value).replace(",", "."));
    const lon = parseFloat(String(document.getElementById("f-lon").value).replace(",", "."));
    if (isFinite(lat) && isFinite(lon)) return { at: [lat, lon], z: 15 };
    const p = C.parties[document.getElementById("f-party").value];
    if (p) return { at: p, z: 13 };
    return { at: [64.5, 26.0], z: 5 };
  }
  function openMap() {
    wrap.hidden = false;
    if (!map) {
      map = L.map("area-map", { doubleClickZoom: false });   // nopeat klikkaukset ovat kulmia, eivät zoomausta
      L.tileLayer(C.tiles, { maxZoom: 19, attribution: C.attribution, referrerPolicy: "strict-origin-when-cross-origin" }).addTo(map);
      layer = L.layerGroup().addTo(map);
      map.on("click", (e) => { pts.push([e.latlng.lat, e.latlng.lng]); sync(true); });
    }
    map.invalidateSize();
    const c = centre();
    if (c.bounds) map.fitBounds(c.bounds.pad(0.3)); else map.setView(c.at, c.z);
    draw();
  }

  // pisteet -> kenttä (ja kartta)
  function sync(redraw) {
    ta.value = geojson();
    showInfo(false);
    if (redraw) draw();
    else if (map) { layer.eachLayer((l) => { if (l instanceof L.Polygon && !l.options.dashArray) l.setLatLngs(pts); }); }
  }
  // kenttä -> pisteet (ja kartta)
  ta.addEventListener("input", () => {
    const r = parse(ta.value);
    if (!r) { showInfo(true); return; }
    pts = r.polys[0] || [];
    others = r.polys.slice(1);
    showInfo(false);
    draw();
  });

  const btn = (id, fn) => { const b = document.getElementById(id); if (b) b.addEventListener("click", fn); };
  btn("area-draw", () => (wrap.hidden ? openMap() : (wrap.hidden = true)));
  btn("area-done", () => { sync(true); wrap.hidden = true; });
  btn("area-undo", () => { pts.pop(); sync(true); });
  btn("area-clear", () => { pts = []; others = []; ta.value = ""; showInfo(false); draw(); });

  const r0 = parse(ta.value);
  if (r0) { pts = r0.polys[0] || []; others = r0.polys.slice(1); }
  showInfo(!r0);
})();

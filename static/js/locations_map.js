/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Sijainnit kartalla: alue (esim. peltolohko) monikulmiona ja piste ympyränä toimijan ketjuvaiheen värillä. */
(function () {
  const D = JSON.parse(document.getElementById("locmap-data").textContent);
  const T = D.t;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const map = L.map("loc-map");
  L.tileLayer(D.tiles, { maxZoom: 19, attribution: D.attribution, referrerPolicy: "strict-origin-when-cross-origin" }).addTo(map);
  const bounds = [];

  // GeoJSON [pituus, leveys] -> Leaflet [leveys, pituus]
  const rings = (a) => (a.type === "Polygon" ? [a.coordinates] : a.coordinates).map((poly) => poly.map((r) => r.map((c) => [c[1], c[0]])));

  D.points.forEach((p) => {
    const html = `<b>${esc(p.name)}</b>${p.active ? "" : ` <span class="pill">${esc(T.inactive)}</span>`}<br>
      ${esc(p.party)} · ${esc(p.stage)}<br><span class="muted">${esc(p.kind)}</span><br>
      <span class="mono">${esc(p.gln)}${p.ext ? " / " + esc(p.ext) : ""}</span><br>
      <a href="${esc(p.events)}">${esc(T.events)}</a>${p.edit ? ` · <a href="${esc(p.edit)}">${esc(T.edit)}</a>` : ""}`;
    const style = { color: p.color, weight: 2, opacity: p.active ? 1 : 0.5, fillOpacity: p.active ? 0.25 : 0.1, dashArray: p.active ? null : "4 4" };
    if (p.area) {
      rings(p.area).forEach((poly) => {
        L.polygon(poly, style).bindPopup(html).bindTooltip(esc(p.name)).addTo(map);
        poly[0].forEach((c) => bounds.push(c));
      });
    }
    if (p.lat !== null && p.lon !== null) {
      L.circleMarker([p.lat, p.lon], { ...style, radius: 7, fillOpacity: p.active ? 0.85 : 0.3, weight: 2 })
        .bindPopup(html).bindTooltip(esc(p.name)).addTo(map);
      bounds.push([p.lat, p.lon]);
    }
  });
  if (bounds.length > 1) map.fitBounds(L.latLngBounds(bounds).pad(0.15), { maxZoom: 15 });
  else if (bounds.length) map.setView(bounds[0], 14);
  else map.setView([64.5, 26.0], 5);
})();

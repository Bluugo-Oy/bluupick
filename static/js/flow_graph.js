/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Prosessin vaiheet verkkona: haarat ja yhtymät.
 * window.flowGraph(box, edges): box sisältää vaihesolmut (lapset, joilla data-key). Solmut asetellaan sarakkeisiin
 * pisimmän polun mukaan (rinnakkaiset haarat allekkain), ja yhdysviivat piirretään SVG:llä. Viereisten
 * sarakkeiden välillä viiva kulkee suoraan (eri riville suorakulmaisesti), sarakkeiden yli hyppäävä yhteys (esim. suoraan kauppaan) kaartaa solmujen alta.
 * edges: [{a, b, on, color}] – on = erän kuljettu reitti (false = käyttämätön, katkoviiva), color = mallissa annettu viivan väri. */
(function () {
  const NS = "http://www.w3.org/2000/svg";

  function layout(box, edges) {
    const nodes = Array.from(box.children).filter((n) => n.dataset && n.dataset.key);
    const keys = nodes.map((n) => n.dataset.key);
    const known = new Set(keys);
    const es = edges.filter((e) => known.has(e.a) && known.has(e.b) && e.a !== e.b);
    const succ = {}, indeg = {}, layer = {};
    keys.forEach((k) => { succ[k] = []; indeg[k] = 0; layer[k] = 0; });
    es.forEach((e) => { succ[e.a].push(e.b); indeg[e.b]++; });
    const queue = keys.filter((k) => !indeg[k]), seen = new Set();
    while (queue.length) {
      const k = queue.shift();
      seen.add(k);
      succ[k].forEach((b) => { layer[b] = Math.max(layer[b], layer[k] + 1); if (--indeg[b] === 0) queue.push(b); });
    }
    let max = Math.max(0, ...keys.filter((k) => seen.has(k) && !k.startsWith("_")).map((k) => layer[k]));
    keys.forEach((k) => { if (!seen.has(k)) layer[k] = ++max; });   // kehä (virheellinen malli): loput perään
    keys.filter((k) => k.startsWith("_")).forEach((k) => { layer[k] = ++max; });   // mallin ulkopuoliset tapahtumat viimeisenä
    const rows = {};
    nodes.forEach((n) => {
      const L = layer[n.dataset.key];
      rows[L] = (rows[L] || 0) + 1;
      n.style.gridColumn = String(L + 1);
      n.style.gridRow = String(rows[L]);
    });
    box.style.gridTemplateColumns = `repeat(${max + 1}, minmax(var(--fg-w, 104px), 1fr))`;
    const skips = es.filter((e) => layer[e.b] !== layer[e.a] + 1);
    box.style.paddingBottom = skips.length ? `${18 + 14 * skips.length}px` : "";
    return { nodes, es, layer, skips };
  }

  function draw(box, g) {
    let svg = box.querySelector(":scope > svg.fg-lines");
    if (!svg) {
      svg = document.createElementNS(NS, "svg");
      svg.setAttribute("class", "fg-lines");
      svg.setAttribute("aria-hidden", "true");
      box.prepend(svg);
    }
    const bb = box.getBoundingClientRect(), sx = box.scrollLeft, sy = box.scrollTop;
    svg.innerHTML = `<defs><marker id="fg-ar-on" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L8 4L0 8z" class="fg-ah on"/></marker>
      <marker id="fg-ar-off" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L8 4L0 8z" class="fg-ah"/></marker></defs>`;
    const rect = {};
    g.nodes.forEach((n) => {
      const r = n.getBoundingClientRect();
      const l = r.left - bb.left + sx, t = r.top - bb.top + sy;
      rect[n.dataset.key] = { l, r: l + r.width, t, b: t + r.height, cx: l + r.width / 2, cy: t + r.height / 2 };
    });
    const bottom = Math.max(0, ...Object.values(rect).map((r) => r.b));
    // piirtoalue solmujen mukaan, ei laatikon vierityslevyden: muuten svg itse leventäisi laatikkoa ja toisi vierityspalkin
    svg.setAttribute("width", Math.max(0, ...Object.values(rect).map((r) => r.r)) + 2);
    svg.setAttribute("height", box.scrollHeight);
    // käyttämättömät ensin, kuljettu reitti päälle
    const order = [...g.es].sort((x, y) => (x.on === y.on ? 0 : x.on ? 1 : -1));
    order.forEach((e) => {
      const A = rect[e.a], B = rect[e.b];
      let d;
      const si = g.skips.indexOf(e);
      if (si < 0) {
        // vierekkäiset sarakkeet: suora vaakaviiva; eri rivillä olevaan käännös suorassa kulmassa välin keskellä
        const mx = (A.r + B.l) / 2, dy = B.cy - A.cy, x0 = A.r + 2, x1 = B.l - 3;
        if (Math.abs(dy) < 1) d = `M${x0} ${A.cy} H${x1}`;
        else {
          const r = Math.max(1, Math.min(6, (mx - x0) - 1, Math.abs(dy) / 2)), sg = dy > 0 ? 1 : -1;
          d = `M${x0} ${A.cy} H${mx - r} Q${mx} ${A.cy} ${mx} ${A.cy + sg * r} V${B.cy - sg * r} Q${mx} ${B.cy} ${mx + r} ${B.cy} H${x1}`;
        }
      } else {
        const y = bottom + 12 + 14 * si, x1 = A.cx + 8, x2 = B.cx - 8;
        d = `M${x1} ${A.b + 2} V${y - 6} Q${x1} ${y} ${x1 + 6} ${y} H${x2 - 6} Q${x2} ${y} ${x2} ${y - 6} V${B.b + 4}`;
      }
      const p = document.createElementNS(NS, "path");
      p.setAttribute("d", d);
      p.setAttribute("class", e.on === false ? "fg-ln" : "fg-ln on");
      let marker = `fg-ar-${e.on === false ? "off" : "on"}`;
      if (/^#[0-9a-f]{6}$/i.test(e.color || "")) {   // mallissa annettu viivan väri (valinnaisen reitin korostus), oma nuolenkärki
        p.style.stroke = e.color;
        marker = `fg-ar-c${e.color.slice(1).toLowerCase()}`;
        if (!svg.querySelector(`#${marker}`)) {
          svg.querySelector("defs").insertAdjacentHTML("beforeend", `<marker id="${marker}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L8 4L0 8z" style="fill:${e.color}"/></marker>`);
        }
      }
      p.setAttribute("marker-end", `url(#${marker})`);
      svg.appendChild(p);
    });
  }

  // reitti: vaiheen seuraavat vaiheet (tyhjä next = järjestyksessä seuraava), sama sääntö kuin palvelimella (chain.engine.edges)
  window.flowNext = function (steps, i) {
    const keys = steps.map((x) => x.key), s = steps[i];
    const nx = (s.next || []).filter((k, j, a) => keys.includes(k) && k !== s.key && a.indexOf(k) === j);
    return nx.length ? nx : (i + 1 < keys.length ? [keys[i + 1]] : []);
  };
  window.flowEdges = function (steps) {
    return steps.flatMap((s, i) => window.flowNext(steps, i).map((b) => ({ a: s.key, b, on: true, color: (s.next_colors || {})[b] })));
  };

  window.flowGraph = function (box, edges) {
    if (!box) return;
    box.classList.add("fg");
    const g = layout(box, edges || []);
    const redraw = () => draw(box, g);
    redraw();
    if (window.ResizeObserver) {
      if (box._fgObs) box._fgObs.disconnect();
      box._fgObs = new ResizeObserver(redraw);
      box._fgObs.observe(box);
    }
  };

  // Django-sivu: <div data-flow="<json-skriptin id>"> solmuineen
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-flow]").forEach((box) => {
      const src = document.getElementById(box.dataset.flow);
      window.flowGraph(box, src ? JSON.parse(src.textContent) : []);
    });
  });
})();

/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Prosessit kuvana: Prosessimallit-sivun Pääprosessit-laatikon suurennuslasi avaa ikkunan, jossa jokainen malli piirretään
 * samalla kaaviolla kuin erän matka prosessisivulla (flow_graph.js): kaikki vaiheet ja reitit samassa kuvassa, haarat
 * rinnakkain ja yhtymät nuolina. Tiedot tulevat sivun JSON-skriptistä (data-picture = skriptin id). */
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let dlg = null;

  function node(s, t) {
    return `<div class="pk-node" data-key="${esc(s.key)}" style="--sc:${esc(s.color || "#3987e5")}"><div class="ic"><i class="fa-solid ${esc(s.icon || "fa-circle")}"></i></div>
      <b>${esc(s.name || s.key)}</b><span>${esc(s.party || t.any_party)}</span><span>${esc(s.biz || t.any_bizstep)}</span></div>`;
  }

  function show(data) {
    const t = data.t || {};
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.className = "pb-picture";
      dlg.addEventListener("click", (e) => { if (e.target.closest("[data-close]") || e.target === dlg) dlg.close(); });
      document.body.appendChild(dlg);
    }
    const models = data.models || [];
    dlg.innerHTML = `<div class="modal-in"><div class="modal-h"><h2><i class="fa-solid fa-route"></i> ${esc(t.title)}</h2>
        <button class="x" type="button" data-close>✕</button></div>
      <p class="muted small" style="margin:0 0 6px">${esc(t.hint)}</p>
      ${models.map((m, i) => `<h3><i class="fa-solid fa-sitemap"></i> ${esc(m.name)} <span class="pill">${esc(m.status)}</span></h3>
        <div class="pk-flow" data-pic="${i}">${m.steps.map((s) => node(s, t)).join("") || `<div class="empty small">${esc(t.empty)}</div>`}</div>`).join("")
        || `<div class="empty small">${esc(t.none)}</div>`}</div>`;
    dlg.showModal();
    if (window.flowGraph) models.forEach((m, i) => window.flowGraph(dlg.querySelector(`[data-pic="${i}"]`), window.flowEdges(m.steps)));
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-picture]");
    if (!b) return;
    e.preventDefault();
    const src = document.getElementById(b.dataset.picture);
    show(src ? JSON.parse(src.textContent) : {});
  });
})();

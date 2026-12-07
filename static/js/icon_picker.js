/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Ikonivalitsin: kaikki ikonit ruudukkona, haku nimellä. window.iconPicker({icons, title, search, current, onPick}). */
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let dlg = null, cb = null;
  function build(o) {
    dlg = document.createElement("dialog");
    dlg.className = "pb-icons";
    dlg.innerHTML = `<div class="modal-in"><div class="modal-h"><h2><i class="fa-solid fa-circle-dot"></i> ${esc(o.title)}</h2>
        <button class="x" type="button" data-close>✕</button></div>
      <input type="search" class="pb-icsearch" placeholder="${esc(o.search)}" aria-label="${esc(o.search)}">
      <div class="pb-icgrid">${(o.icons || []).map((n) => `<button type="button" data-icon="${esc(n)}" title="${esc(n)}"><i class="fa-solid ${esc(n)}"></i><span>${esc(n.replace(/^fa-/, ""))}</span></button>`).join("")}</div></div>`;
    document.body.appendChild(dlg);
    dlg.addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      dlg.querySelectorAll("[data-icon]").forEach((b) => { b.hidden = q && !b.dataset.icon.includes(q); });
    });
    dlg.addEventListener("click", (e) => {
      if (e.target.closest("[data-close]") || e.target === dlg) { dlg.close(); return; }
      const b = e.target.closest("[data-icon]");
      if (!b) return;
      dlg.close();
      if (cb) cb(b.dataset.icon);
    });
  }
  window.iconPicker = function (o) {
    if (!dlg) build(o);
    cb = o.onPick;
    dlg.querySelectorAll("[data-icon]").forEach((b) => { b.classList.toggle("on", b.dataset.icon === o.current); b.hidden = false; });
    const q = dlg.querySelector(".pb-icsearch");
    q.value = "";
    dlg.showModal();
    q.focus();
  };
})();

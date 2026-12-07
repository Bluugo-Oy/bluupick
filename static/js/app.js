/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Bluupick – yhteinen käyttöliittymälogiikka. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const csrf = () => document.body.dataset.csrf;

  window.toast = function (msg) {
    const t = document.createElement("div");
    t.className = "toast";
    t.textContent = msg;
    $("#toasts").appendChild(t);
    setTimeout(() => t.remove(), 4200);
  };

  // teema
  document.addEventListener("click", async (ev) => {
    const b = ev.target.closest("#themebtn");
    if (!b) return;
    const r = await fetch(document.body.dataset.themeUrl, { method: "POST", headers: { "X-CSRFToken": csrf() } });
    const j = await r.json();
    document.documentElement.dataset.theme = j.theme;
    b.innerHTML = j.theme === "light" ? '<i class="fa-solid fa-moon"></i>' : '<i class="fa-solid fa-sun"></i>';
    $$("canvas[data-chart]").forEach((c) => c._chart && (c._chart.destroy(), drawChart(c)));
  });

  // modaali: htmx tuo sisällön #modal-body:hin
  document.addEventListener("htmx:afterSwap", (ev) => {
    if (ev.detail.target.id === "modal-body") {
      const d = $("#modal");
      if (!d.open) d.showModal();
    }
  });
  document.addEventListener("click", (ev) => {
    const d = $("#modal");
    if (ev.target === d) d.close();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.matches(".mon-row,[hx-get][role=button]")) ev.target.click();
  });

  // välilehdet: [data-tab] napit ja [data-pane] paneelit samassa säiliössä
  document.addEventListener("click", (ev) => {
    const t = ev.target.closest("[data-tab]");
    if (!t) return;
    const box = t.closest(".modal-in, .card, section, form") || document;
    $$("[data-tab]", box).forEach((x) => x.classList.toggle("active", x === t));
    $$("[data-pane]", box).forEach((p) => (p.hidden = p.dataset.pane !== t.dataset.tab));
  });

  // esimerkkisanoma kirjaussivulla
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-fill]");
    if (!b) return;
    const src = document.getElementById(b.dataset.fill);
    const ta = $("#payload");
    ta.value = src.tagName === "TEMPLATE" ? src.innerHTML.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&").trim() : src.textContent.trim();
    const pasteTab = $('[data-tab="paste"]');
    pasteTab && pasteTab.click();
  });

  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // avattavat laatikot (details.fold[data-keep]): auki/kiinni muistetaan selaimessa laatikon id:llä
  const FK = "bepcis.fold";
  let folds = {};
  try { folds = JSON.parse(localStorage.getItem(FK) || "{}"); } catch (e) { folds = {}; }
  window.foldOpen = (id, def = true) => (id in folds ? folds[id] : def);
  document.querySelectorAll("details.fold[data-keep][id]").forEach((d) => { d.open = window.foldOpen(d.id, d.open); });
  document.addEventListener("toggle", (ev) => {
    const d = ev.target;
    if (!(d instanceof HTMLDetailsElement) || !d.matches("details.fold[data-keep][id]")) return;
    folds[d.id] = d.open;
    try { localStorage.setItem(FK, JSON.stringify(folds)); } catch (e) { /* ei tallennusta */ }
  }, true);

  // info-napit
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest(".info-btn");
    if (!b) return;
    $("#modal-body").innerHTML = `<div class="modal-in"><div class="modal-h"><h2><i class="fa-solid fa-circle-info"></i> ${esc(b.dataset.title)}</h2>
      <button class="x" onclick="this.closest('dialog').close()">✕</button></div><p>${esc(b.dataset.info)}</p></div>`;
    $("#modal").showModal();
  });

  // ---------------------------------------------------------------- kaaviot
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  function drawChart(c) {
    const data = JSON.parse(document.getElementById(c.dataset.src).textContent);
    const ink = css("--muted"), grid = css("--line");
    if (c.dataset.chart === "stack") {
      c._chart = new Chart(c, {
        type: "bar",
        data: {
          labels: data.labels,
          datasets: data.series.map((s) => ({
            label: s.label, data: s.data, backgroundColor: css("--s-" + s.key),
            borderColor: css("--solid"), borderWidth: { top: 2 }, borderRadius: 4, borderSkipped: "bottom",
            barPercentage: 0.72, categoryPercentage: 0.8,
          })),
        },
        options: {
          maintainAspectRatio: false, animation: { duration: 300 },
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "bottom", labels: { color: ink, boxWidth: 10, boxHeight: 10, useBorderRadius: true, borderRadius: 3 } },
            tooltip: { backgroundColor: css("--solid"), titleColor: css("--text"), bodyColor: css("--text"), borderColor: css("--border"), borderWidth: 1 },
          },
          scales: {
            x: { stacked: true, ticks: { color: ink }, grid: { display: false } },
            y: { stacked: true, ticks: { color: ink }, grid: { color: grid }, border: { display: false } },
          },
        },
      });
    }
  }
  window.addEventListener("load", () => {
    $$("canvas[data-chart]").forEach(drawChart);
    const o = $("[data-open='1']");
    if (o) o.click();
  });
})();

/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* AI-apuri: ponnahdusikkuna kaikilla sivuilla + oma sivu. Vastaukset kevyellä markdown-muunnoksella. */
(function () {
  const $ = (s) => document.querySelector(s);
  const T = JSON.parse(($("#ai-t") || { textContent: "{}" }).textContent || "{}");
  const pop = $("#aipop");
  const url = pop ? pop.dataset.url : "/ai/ask/";
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function md(src) {
    const lines = esc(src).split("\n");
    let html = "", list = null, table = [];
    const inline = (t) => t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/)[^)\s]+)\)/g, '<a href="$2">$1</a>');
    const flushTable = () => {
      if (!table.length) return;
      const rows = table.filter((r) => !/^\|?\s*:?-{2,}/.test(r)).map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim())));
      html += `<div class="tbl"><table><thead><tr>${rows[0].map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rows.slice(1).map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
      table = [];
    };
    for (const raw of lines) {
      const l = raw.trimEnd();
      if (/^\s*\|.*\|\s*$/.test(l)) { if (list) { html += `</${list}>`; list = null; } table.push(l.trim()); continue; }
      flushTable();
      const ul = l.match(/^\s*[-*•]\s+(.*)/), ol = l.match(/^\s*\d+[.)]\s+(.*)/);
      if (ul || ol) {
        const tag = ul ? "ul" : "ol";
        if (list !== tag) { if (list) html += `</${list}>`; html += `<${tag}>`; list = tag; }
        html += `<li>${inline((ul || ol)[1])}</li>`;
        continue;
      }
      if (list) { html += `</${list}>`; list = null; }
      const h = l.match(/^#{1,4}\s+(.*)/);
      if (h) html += `<p><b>${inline(h[1])}</b></p>`;
      else if (l.trim()) html += `<p>${inline(l)}</p>`;
    }
    flushTable();
    if (list) html += `</${list}>`;
    return html;
  }

  function chat(log, form, ta, sugg) {
    const history = [];
    async function send(q) {
      q = (q || "").trim();
      if (!q) return;
      sugg && (sugg.hidden = sugg.closest(".ai-log") ? true : sugg.hidden);
      log.insertAdjacentHTML("beforeend", `<div class="ai-msg u">${esc(q)}</div>`);
      const wait = document.createElement("div");
      wait.className = "ai-msg a";
      wait.innerHTML = `<span class="muted"><i class="fa-solid fa-wand-magic-sparkles"></i> ${esc(T.thinking || "…")}</span><span class="dots"></span>`;
      log.appendChild(wait);
      log.scrollTop = log.scrollHeight;
      try {
        const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": document.body.dataset.csrf },
          body: JSON.stringify({ q, history, page: document.title }) });
        const j = await r.json();
        if (j.ok) {
          wait.innerHTML = md(j.answer) + (j.tools && j.tools.length ? `<div class="tools"><i class="fa-solid fa-database"></i> ${esc(T.tools || "")}: ${[...new Set(j.tools)].join(", ")}</div>` : "");
          history.push({ role: "user", text: q }, { role: "assistant", text: j.answer });
        } else {
          wait.innerHTML = `<p class="st-warn"><i class="fa-solid fa-plug-circle-xmark"></i> ${esc(j.error)}</p>`;
        }
      } catch (e) {
        wait.innerHTML = `<p class="st-fail">${esc(T.error || "Error")}</p>`;
      }
      log.scrollTop = log.scrollHeight;
    }
    form.addEventListener("submit", (e) => { e.preventDefault(); const q = ta.value; ta.value = ""; send(q); });
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
    sugg && sugg.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) send(b.textContent); });
    return send;
  }

  let popSend = null;
  if (pop) {
    popSend = chat($("#ailog"), $("#aiform"), $("#aiq"), $("#aisugg"));
    $("#aifab").addEventListener("click", () => { pop.hidden = !pop.hidden; if (!pop.hidden) $("#aiq").focus(); });
    $("#aiclose").addEventListener("click", () => (pop.hidden = true));
  }
  const pageLog = $("#ailog2");
  if (pageLog) {
    chat(pageLog, $("#aiform2"), $("#aiq2"), $("#aisugg2"));
    if (pop) { pop.remove(); $("#aifab").remove(); }
  }
  // laatikoiden AI-napit
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".ai-ask");
    if (!b || !popSend) return;
    pop.hidden = false;
    popSend(b.dataset.q);
  });
})();

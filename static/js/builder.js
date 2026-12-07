/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Mobiilinäyttöjen rakentaja: HTML5-raahaus paletista puhelimeen, ominaisuudet ja EPCIS-esikatselu. */
(function () {
  const D = JSON.parse(document.getElementById("mb-data").textContent);
  const S = D.screen;
  const T = D.t;
  const LANG = D.lang;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const PAL = Object.fromEntries(D.palette.map((p) => [p.type, p]));
  const pal = document.getElementById("mbpal");
  pal.innerHTML = D.palette.map((p) => `<div class="fld" draggable="true" data-type="${p.type}"><i class="fa-solid ${p.icon}"></i> ${esc(p.label)}<em>${esc(p.target)}</em></div>`).join("");
  if (!S) return;
  const drop = document.getElementById("mbdrop");
  const head = document.getElementById("mbhead");
  const props = document.getElementById("mbprops");
  const preview = document.getElementById("mbpreview");
  let sel = null, dragType = null, dragIndex = null, dirty = false;
  const L = (o) => (o && (o[LANG] || o.en || o.fi)) || "";
  const uid = () => Math.random().toString(36).slice(2, 7);
  const STEP = Object.fromEntries((D.steps || []).map((x) => [x.value, x]));
  const ILMD = Object.fromEntries((D.ilmd || []).map((o) => [o.key, o.label]));
  const step = () => STEP[S.step] || null;
  // prosessin vaiheeseen sidotun näytön tapahtuman pohja tulee vaiheesta
  function syncStep() {
    const st = step();
    if (st) Object.assign(S, { event_type: st.event_type, action: st.action || "OBSERVE", biz_step: st.biz_step, disposition: st.disposition });
  }
  // erätiedot, jotka näytön kentät kirjoittavat (vastaa palvelimen mobile.steps.covered)
  function covered() {
    const out = new Set(S.event_type === "TransformationEvent" ? D.transform_writes : []);
    for (const f of S.fields) {
      (D.writes[f.type] || []).forEach((k) => out.add(k));
      if (f.type === "lot_data" && f.key) out.add(f.key);
    }
    return out;
  }

  const MOCK = {
    scan_sscc: '<i class="fa-solid fa-camera"></i> (00) 3 6430… ', new_sscc: '<i class="fa-solid fa-tag"></i> SSCC auto',
    product_qty: '<i class="fa-solid fa-basket-shopping"></i> … · 120', input_lots: '<i class="fa-solid fa-arrow-right-to-bracket"></i> KIV-… kg',
    harvest: '<i class="fa-solid fa-seedling"></i> … · 2026-07-12', lot_data: "…", best_before: '<i class="fa-solid fa-calendar"></i> 2026-07-17',
    temperature: "4.0 °C", quality: "°Brix · I", crates: "0", destination: '<i class="fa-solid fa-truck"></i> …', biz_tx: "DA-…",
    gps: '<i class="fa-solid fa-location-crosshairs"></i> 62.62, 27.12', note: "…", info: "",
    pack_into: '<i class="fa-solid fa-box"></i> … · 480 kpl',
  };

  function render() {
    head.style.setProperty("--hc", S.color);
    head.innerHTML = `<b><i class="fa-solid ${esc(S.icon)}"></i> ${esc(L(S.title))}</b><small>${esc(L(S.help))}</small>`;
    drop.innerHTML = `<div class="mb-gap" data-gap="0"></div>` + S.fields.map((f, i) => `
      <div class="mb-item ${sel === i ? "sel" : ""}" draggable="true" data-i="${i}">
        <button class="del" data-del="${i}" title="${esc(T.delete)}"><i class="fa-solid fa-xmark"></i></button>
        <div class="lbl"><i class="fa-solid ${PAL[f.type]?.icon || "fa-circle"}"></i> ${esc(L(f.label) || PAL[f.type]?.label)}${f.required ? " *" : ""}<em>${esc(f.target || PAL[f.type]?.target)}</em></div>
        ${f.type === "info" ? `<div style="font-size:12px;color:#4a5a66;margin-top:4px">${esc(L(f.text))}</div>` : `<div class="mock">${MOCK[f.type] || ""}</div>`}
      </div><div class="mb-gap" data-gap="${i + 1}"></div>`).join("") + (S.fields.length ? "" : `<div class="m-empty muted" style="text-align:center;color:#8a99a5;padding:30px">${esc(T.drop)}</div>`);
    renderProps();
    renderPreview();
  }

  function langInputs(key, obj) {
    return `<div class="langs">${D.langs.map((lg) => `<span>${lg.toUpperCase()}</span><input type="text" data-k="${key}" data-lg="${lg}" value="${esc((obj || {})[lg] || "")}">`).join("")}</div>`;
  }
  function selectOpts(map, cur) {
    return Object.entries(map).map(([k, v]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${esc(v)} (${k})</option>`).join("");
  }

  function renderProps() {
    if (sel === null || !S.fields[sel]) {
      const st = step();
      const lock = st ? "disabled" : "";
      const opts = Object.entries((D.steps || []).reduce((g, x) => ((g[x.model] = g[x.model] || []).push(x), g), {}))
        .map(([m, xs]) => `<optgroup label="${esc(m)}">${xs.map((x) => `<option value="${esc(x.value)}" ${x.value === S.step ? "selected" : ""}>${esc(x.step)}${x.party ? " · " + esc(x.party) : ""}</option>`).join("")}</optgroup>`).join("");
      const lost = S.step && !st ? `<p class="hint" style="color:var(--warn)">${esc(T.lost)}</p>` : "";
      let needs = "";
      if (st && st.required.length) {
        const have = covered();
        needs = `<div class="mb-needs"><b>${esc(T.needs)}</b>${st.required.map((k) => `<div class="${have.has(k) ? "st-ok" : "st-warn"}"><i class="fa-solid ${have.has(k) ? "fa-circle-check" : "fa-triangle-exclamation"}"></i> ${esc(ILMD[k] || k)} <span class="mono muted">${esc(k)}</span> · ${esc(have.has(k) ? T.covered : T.missing)}</div>`).join("")}</div>`;
      }
      props.innerHTML = `<h3>${esc(T.screen)}</h3>
        <div class="row"><label>${esc(T.step)}</label><select data-s="step"><option value="">${esc(T.no_step)}</option>${opts}</select>
          <span class="hint">${esc(T.step_hint)}</span>${lost}</div>
        ${st ? `<button class="btn sm" type="button" id="mbstepf"><i class="fa-solid fa-plus"></i> ${esc(T.add_step_fields)}</button>${needs}` : ""}
        <div class="row" style="margin-top:10px"><label>${esc(T.title)}</label>${langInputs("s.title", S.title)}</div>
        <div class="row"><label>${esc(T.help)}</label>${langInputs("s.help", S.help)}</div>
        <div class="grid g2"><div class="row"><label>${esc(T.icon)}</label><button type="button" class="btn ghost pb-iconbtn" id="mbicon"><i class="fa-solid ${esc(S.icon)}" style="color:${esc(S.color)}"></i> <span class="mono small">${esc(S.icon)}</span></button></div>
          <div class="row"><label>${esc(T.color)}</label><input type="color" data-s="color" value="${esc(S.color)}"></div></div>
        <div class="grid g2"><div class="row"><label>${esc(T.etype)}${st ? ` <span class="muted small">· ${esc(T.from_step)}</span>` : ""}</label><select data-s="event_type" ${lock}>${selectOpts(D.event_types, S.event_type)}</select></div>
          <div class="row"><label>${esc(T.action)}</label><select data-s="action" ${lock}>${["ADD", "OBSERVE", "DELETE"].map((a) => `<option ${a === S.action ? "selected" : ""}>${a}</option>`).join("")}</select></div></div>
        <div class="row"><label>${esc(T.bizstep)}${st ? ` <span class="muted small">· ${esc(T.from_step)}</span>` : ""}</label><select data-s="biz_step" ${lock}>${selectOpts(D.biz_steps, S.biz_step)}</select></div>
        <div class="row"><label>${esc(T.disp)}</label><select data-s="disposition" ${lock}><option value="">–</option>${selectOpts(D.dispositions, S.disposition)}</select></div>
        <label class="chk"><input type="checkbox" data-s="active" ${S.active ? "checked" : ""}> ${esc(T.active)}</label>
        <p class="muted small">${esc(T.select)}</p>`;
      document.getElementById("mbicon").onclick = () => window.iconPicker({ icons: D.icons, title: T.icon_pick, search: T.icon_search, current: S.icon,
        onPick: (n) => { S.icon = n; dirty = true; render(); } });
      const sf = document.getElementById("mbstepf");
      if (sf) sf.onclick = addStepFields;
    } else {
      const f = S.fields[sel];
      const p = PAL[f.type];
      let extra = "";
      if (f.type === "scan_sscc") extra = `<label class="chk"><input type="checkbox" data-f="multiple" ${f.multiple ? "checked" : ""}> ${esc(T.multiple)}</label>
        <div class="row"><label>${esc(T.source)}</label><select data-f="source">${[["incoming", T.src_incoming], ["received", T.src_received], ["mine", T.src_mine], ["transit", T.src_transit]].map(([k, v]) => `<option value="${k}" ${f.source === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div class="row"><label>${esc(T.target)}</label><select data-f="target">${["epcList", "parentID", "childEPCs", "inputEPCList", "outputEPCList"].map((k) => `<option ${f.target === k ? "selected" : ""}>${k}</option>`).join("")}</select></div>`;
      if (f.type === "product_qty") extra = `<div class="row"><label>${esc(T.level)}</label><select data-f="level">${[["", T.lvl_any], ["bulk", T.lvl_bulk], ["consumer", T.lvl_consumer], ["case", T.lvl_case]].map(([k, v]) => `<option value="${k}" ${(f.level || "") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div class="row"><label>${esc(T.lot_mode)}</label><select data-f="lot_mode">${[["auto", T.lot_auto], ["manual", T.lot_manual], ["stock", T.lot_stock]].map(([k, v]) => `<option value="${k}" ${f.lot_mode === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div class="row"><label>${esc(T.target)}</label><select data-f="target">${["quantityList", "childQuantityList", "inputQuantityList", "outputQuantityList"].map((k) => `<option ${f.target === k ? "selected" : ""}>${k}</option>`).join("")}</select></div>`;
      if (f.type === "destination") extra = `<div class="row"><label>${esc(T.stage)}</label><select data-f="stage"><option value="">–</option>${selectOpts(D.stages, f.stage)}</select></div>`;
      if (f.type === "biz_tx") extra = `<div class="row"><label>${esc(T.tx)}</label><select data-f="tx_type">${["desadv", "po", "recadv", "inv", "bol", "prodorder"].map((k) => `<option ${f.tx_type === k ? "selected" : ""}>${k}</option>`).join("")}</select></div>`;
      if (f.type === "best_before") extra = `<div class="row"><label>${esc(T.days)}</label><input type="number" data-f="days" value="${f.days || 5}"></div>`;
      if (f.type === "lot_data") {
        const keys = Object.entries(ILMD);
        if (f.key && !(f.key in ILMD)) keys.push([f.key, ""]);
        extra = `<div class="row"><label>${esc(T.key)}</label><select data-f="key"><option value="">–</option>${keys.map(([k, l]) => `<option value="${esc(k)}" ${k === f.key ? "selected" : ""}>${esc(l ? `${l} – ${k}` : k)}</option>`).join("")}</select></div>
          <div class="row"><label>${esc(T.input)}</label><select data-f="input">${[["text", T.in_text], ["date", T.in_date], ["number", T.in_number]].map(([k, v]) => `<option value="${k}" ${(f.input || "text") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>`;
      }
      if (f.type === "info") extra = `<div class="row"><label>${esc(T.text)}</label>${langInputs("f.text", f.text)}</div>`;
      props.innerHTML = `<h3><i class="fa-solid ${p.icon}"></i> ${esc(T.field)}: ${esc(p.label)}</h3>
        <div class="mb-epcis">→ ${esc(f.target || p.target)}</div>
        <div class="row" style="margin-top:10px"><label>${esc(T.label)}</label>${langInputs("f.label", f.label)}</div>
        ${f.type !== "info" ? `<label class="chk"><input type="checkbox" data-f="required" ${f.required ? "checked" : ""}> ${esc(T.required)}</label>` : ""}
        <div style="margin-top:10px">${extra}</div>
        <button class="btn sm ghost" type="button" id="mbback" style="margin-top:8px"><i class="fa-solid fa-arrow-left"></i> ${esc(T.screen)}</button>`;
      document.getElementById("mbback").onclick = () => { sel = null; render(); };
    }
  }

  function renderPreview() {
    const ev = { type: S.event_type, eventTime: "…", eventTimeZoneOffset: "+03:00" };
    if (S.event_type !== "TransformationEvent") ev.action = S.action;
    ev.bizStep = S.biz_step;
    if (S.disposition) ev.disposition = S.disposition;
    ev.readPoint = { id: "https://id.gs1.org/414/<GLN>/254/<ext>" };
    ev.bizLocation = { id: "https://id.gs1.org/414/<GLN>" };
    for (const f of S.fields) {
      const tg = f.target || PAL[f.type]?.target;
      if (f.type === "scan_sscc") { if (tg === "parentID") ev.parentID = "https://id.gs1.org/00/<SSCC>"; else (ev[tg] = ev[tg] || []).push("https://id.gs1.org/00/<SSCC>"); }
      else if (f.type === "new_sscc") ev.parentID = "https://id.gs1.org/00/<new SSCC>";
      else if (f.type === "product_qty") (ev[tg] = ev[tg] || []).push({ epcClass: "https://id.gs1.org/01/<GTIN>/10/<lot>", quantity: 0, ...(f.level === "bulk" ? { uom: "KGM" } : {}) });
      else if (f.type === "input_lots") (ev.inputQuantityList = ev.inputQuantityList || []).push({ epcClass: "https://id.gs1.org/01/<GTIN>/10/<lot>", quantity: 0, uom: "KGM" });
      else if (f.type === "harvest") Object.assign(ev.ilmd = ev.ilmd || {}, { "cbvmda:harvestStartDate": "…", "cbvmda:countryOfOrigin": "FI", "cbvmda:farmList": ["<GLN>"], "bg:fieldName": "…", "bg:variety": "…" });
      else if (f.type === "best_before") (ev.ilmd = ev.ilmd || {})["cbvmda:bestBeforeDate"] = "…";
      else if (f.type === "lot_data") { if (f.key) (ev.ilmd = ev.ilmd || {})[f.key] = "…"; }
      else if (f.type === "temperature") ev.sensorElementList = [{ sensorReport: [{ type: "gs1:Temperature", value: 0, uom: "CEL" }] }];
      else if (f.type === "quality") { ev["bg:brix"] = 0; ev["bg:qualityClass"] = "I"; }
      else if (f.type === "destination") { ev.sourceList = [{ type: "owning_party", source: "https://id.gs1.org/417/<own GLN>" }]; ev.destinationList = [{ type: "owning_party", destination: "https://id.gs1.org/417/<GLN>" }]; }
      else if (f.type === "biz_tx") (ev.bizTransactionList = ev.bizTransactionList || []).push({ type: f.tx_type || "desadv", bizTransaction: "urn:epcglobal:cbv:bt:<GLN>:…" });
      else if (tg && tg.startsWith("bg:")) ev[tg] = "…";
    }
    if (S.event_type === "TransformationEvent") Object.assign(ev.ilmd = ev.ilmd || {}, { "cbvmda:countryOfOrigin": "FI", "cbvmda:farmList": "← inputs", "bg:originLots": "← inputs" });
    preview.textContent = JSON.stringify(ev, null, 2);
  }

  // ---------------------------------------------------------- muokkaus
  props.addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset.k) {
      const [scope, key] = t.dataset.k.split(".");
      const obj = scope === "s" ? S : S.fields[sel];
      obj[key] = { ...(obj[key] || {}), [t.dataset.lg]: t.value };
    } else if (t.dataset.s === "step") {
      S.step = t.value;
      syncStep();
    } else if (t.dataset.s) {
      S[t.dataset.s] = t.type === "checkbox" ? t.checked : t.value;
    } else if (t.dataset.f) {
      S.fields[sel][t.dataset.f] = t.type === "checkbox" ? t.checked : (t.type === "number" ? +t.value : t.value);
    }
    dirty = true;
    const keep = document.activeElement && document.activeElement.dataset;
    head.innerHTML = `<b><i class="fa-solid ${esc(S.icon)}"></i> ${esc(L(S.title))}</b><small>${esc(L(S.help))}</small>`;
    head.style.setProperty("--hc", S.color);
    if (e.type === "input" && (t.tagName === "SELECT" || t.type === "checkbox")) render();
    else { renderPreview(); refreshItems(); }
  });
  props.addEventListener("change", (e) => { if (e.target.tagName === "SELECT" || e.target.type === "checkbox") render(); });
  function refreshItems() {
    drop.querySelectorAll(".mb-item").forEach((el) => {
      const f = S.fields[+el.dataset.i];
      el.querySelector(".lbl").childNodes[1].textContent = " " + (L(f.label) || PAL[f.type]?.label) + (f.required ? " *" : "");
    });
  }

  drop.addEventListener("click", (e) => {
    const d = e.target.closest("[data-del]");
    if (d) { S.fields.splice(+d.dataset.del, 1); sel = null; dirty = true; render(); return; }
    const it = e.target.closest(".mb-item");
    if (it) { sel = +it.dataset.i; render(); }
  });

  function addField(type, at) {
    const p = PAL[type];
    const f = { id: type.slice(0, 2) + uid(), type, label: { ...(p.default_label || {}) }, required: type !== "note" && type !== "gps" && type !== "info" };
    if (type === "scan_sscc") Object.assign(f, { multiple: true, source: "incoming", target: "epcList" });
    if (type === "product_qty") Object.assign(f, { level: "", lot_mode: "auto", target: "quantityList" });
    if (type === "info") f.text = { fi: "Ohje", en: "Instruction", sv: "Instruktion", de: "Anleitung" };
    if (type === "lot_data") Object.assign(f, { key: "", input: "text" });
    S.fields.splice(at ?? S.fields.length, 0, f);
    sel = at ?? S.fields.length - 1;
    dirty = true;
    render();
  }
  // vaiheen ehdottamat kentät, joita näytöllä ei vielä ole (erätietokentät avaimen mukaan)
  function addStepFields() {
    const st = step();
    if (!st) return;
    for (const g of st.suggested) {
      const has = S.fields.some((f) => f.type === g.type && (g.type !== "lot_data" || f.key === g.key));
      if (has) continue;
      addField(g.type);
      const f = S.fields[S.fields.length - 1];
      Object.assign(f, g);
      if (g.type === "lot_data") { f.label = Object.fromEntries(D.langs.map((lg) => [lg, ILMD[g.key] || g.key])); f.input = /Date$/.test(g.key) ? "date" : "text"; }
    }
    sel = null;
    render();
  }
  pal.addEventListener("click", (e) => { const f = e.target.closest(".fld"); if (f) addField(f.dataset.type); });
  pal.addEventListener("dragstart", (e) => { const f = e.target.closest(".fld"); dragType = f?.dataset.type; dragIndex = null; e.dataTransfer.setData("text/plain", dragType || ""); });
  drop.addEventListener("dragstart", (e) => { const it = e.target.closest(".mb-item"); if (it) { dragIndex = +it.dataset.i; dragType = null; it.classList.add("drag"); e.dataTransfer.setData("text/plain", "move"); } });
  drop.addEventListener("dragend", () => drop.querySelectorAll(".drag").forEach((x) => x.classList.remove("drag")));
  function gapAt(y) {
    const gaps = Array.from(drop.querySelectorAll(".mb-gap"));
    let best = gaps[gaps.length - 1], bd = Infinity;
    for (const g of gaps) { const r = g.getBoundingClientRect(); const d = Math.abs(r.top + r.height / 2 - y); if (d < bd) { bd = d; best = g; } }
    return best;
  }
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("over");
    drop.querySelectorAll(".mb-gap").forEach((g) => g.classList.remove("on"));
    gapAt(e.clientY).classList.add("on");
  });
  drop.addEventListener("dragleave", (e) => { if (!drop.contains(e.relatedTarget)) { drop.classList.remove("over"); drop.querySelectorAll(".mb-gap").forEach((g) => g.classList.remove("on")); } });
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    const at = +gapAt(e.clientY).dataset.gap;
    if (dragType) addField(dragType, at);
    else if (dragIndex !== null) {
      const [f] = S.fields.splice(dragIndex, 1);
      const to = at > dragIndex ? at - 1 : at;
      S.fields.splice(to, 0, f);
      sel = to; dirty = true; render();
    }
    dragType = dragIndex = null;
  });

  document.getElementById("mbsave").addEventListener("click", async () => {
    const r = await fetch(D.save_url, { method: "POST", headers: { "X-CSRFToken": document.body.dataset.csrf, "Content-Type": "application/json" }, body: JSON.stringify(S) });
    if (r.ok) { dirty = false; window.toast && toast(T.saved); }
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  syncStep();
  render();
})();

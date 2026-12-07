/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Bluupick-mobiilikirjaus: roolin näytöt -> lomake -> EPCIS 2.0 -tapahtuma. */
(function () {
  const SCREENS = JSON.parse(document.getElementById("m-screens").textContent);
  const T = JSON.parse(document.getElementById("m-texts").textContent);
  const body = document.getElementById("mbody");
  const csrf = document.body.dataset.csrf;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let state = {};

  function home() {
    if (!SCREENS.length) {
      body.innerHTML = `<div class="m-empty"><i class="fa-solid fa-mobile-screen" style="font-size:34px"></i><p>${esc(T.none)}</p></div>`;
      return;
    }
    body.innerHTML = `<div class="m-tiles">${SCREENS.map((s) => `
      <button class="m-tile" style="--c:${esc(s.color)}" data-s="${+s.id}"><i class="fa-solid ${esc(s.icon)}"></i>
        <b>${esc(s.title)}</b><small>${esc(s.biz_step_label)}${s.party ? ` · ${esc(s.party)}` : ""}</small></button>`).join("")}</div>`;
    body.querySelectorAll("[data-s]").forEach((b) => b.addEventListener("click", () => open(+b.dataset.s)));
  }

  // ------------------------------------------------------------ GS1-koodin tulkinta (Digital Link, HRI, pelkkä SSCC)
  function parseCode(t) {
    t = (t || "").trim();
    let m = t.match(/\/00\/(\d{18})/);
    if (m) return "https://id.gs1.org/00/" + m[1];
    m = t.match(/\(00\)\s*(\d{18})/);
    if (m) return "https://id.gs1.org/00/" + m[1];
    if (/^\d{18}$/.test(t)) return "https://id.gs1.org/00/" + t;
    if (/^00\d{18}$/.test(t)) return "https://id.gs1.org/00/" + t.slice(2);
    return t;
  }

  async function startScan(cb, holder) {
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices) {
      alert(T.noscan);
      return;
    }
    const det = new BarcodeDetector({ formats: ["qr_code", "data_matrix", "code_128", "ean_13"] });
    const v = document.createElement("video");
    v.className = "m-video";
    v.setAttribute("playsinline", "");
    holder.appendChild(v);
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    v.srcObject = stream;
    await v.play();
    const stop = () => { stream.getTracks().forEach((t) => t.stop()); v.remove(); };
    const tick = async () => {
      if (!v.isConnected) return;
      try {
        const codes = await det.detect(v);
        if (codes.length) { stop(); cb(codes[0].rawValue); return; }
      } catch (e) { /* jatketaan */ }
      requestAnimationFrame(tick);
    };
    tick();
  }

  // ------------------------------------------------------------ kenttien piirto
  const R = {
    info: (f) => `<div class="m-help">${esc(f.text?.[document.documentElement.lang] || f.text?.fi || f.label)}</div>`,
    scan_sscc: (f, o) => `<div class="m-row"><input data-in="${f.id}" placeholder="${esc(T.type)}"><button type="button" class="m-btn scan" data-scan="${f.id}"><i class="fa-solid fa-camera"></i></button>
        <button type="button" class="m-btn" data-addcode="${f.id}"><i class="fa-solid fa-plus"></i></button></div>
      <div class="m-sel" data-sel="${f.id}"></div><div data-cam="${f.id}"></div>
      ${(o || []).length ? `<div class="m-sug">${esc(T.suggest)}</div><div class="m-chips">${o.map((x) => `<button type="button" class="m-chip" data-pick="${f.id}" data-v="${esc(x.value)}"><i class="fa-solid fa-pallet"></i><span><span class="mono">${esc(x.label)}</span><small>${esc(x.sub || "")}</small></span></button>`).join("")}</div>` : ""}`,
    new_sscc: (f) => `<div class="m-note"><i class="fa-solid fa-tag"></i> ${esc(f.label)} (SSCC): ${esc(T.auto)}</div>`,
    product_qty: (f, o, all) => {
      const stock = all[f.id + "_lots"] || [];
      const items = o || [];
      return `${f.lot_mode === "stock" && stock.length ? `<div class="m-chips">${stock.map((x) => `<button type="button" class="m-chip" data-lotpick="${f.id}" data-key="${esc(x.value)}" data-gtin="${x.gtin}" data-uom="${x.uom === "KGM" ? "KGM" : ""}"><i class="fa-solid fa-box"></i><span>${esc(x.label)}</span></button>`).join("")}</div>` : ""}
        <select data-gtin="${f.id}" ${f.lot_mode === "stock" && stock.length ? "hidden" : ""}>${items.length === 1 ? "" : `<option value="">${esc(T.choose)}</option>`}${items.map((x) => `<option value="${x.value}" data-uom="${x.uom}">${esc(x.label)}</option>`).join("")}</select>
        <div class="m-row" style="margin-top:8px">${f.lot_mode === "manual" ? `<input data-lot="${f.id}" placeholder="${esc(T.lot)}">` : ""}
          <input data-qty="${f.id}" inputmode="decimal" placeholder="${esc(qtyLabel(items.length === 1 ? items[0].uom : null))}"></div>
        ${f.lot_mode === "auto" && !state.s.fields.some((x) => x.type === "harvest") ? `<div class="m-sug">${esc(T.lot)}: ${esc(T.auto)}</div>` : ""}`;
    },
    // sadonkorjuun pakkaus: kuluttajapakkaus + kappalemäärä (lasketaan kiloista, jos tuotteella on nettopaino)
    pack_into: (f, o) => `<select data-pack="${f.id}">${(o || []).length === 1 ? "" : `<option value="">${esc(T.choose)}</option>`}${(o || []).map((x) => `<option value="${x.value}" data-net="${+x.net_g || 0}">${esc(x.label)}</option>`).join("")}</select>
      <div class="m-row" style="margin-top:8px"><input data-packqty="${f.id}" inputmode="numeric" placeholder="${esc(T.qty)} (${esc(T.pcs)})"></div>`,
    // raaka-aine-erät lavalle: erä alasvetovalikosta tai lavalapusta + kilot, plus lisää rivin; samalle lavalle monta erää
    input_lots: (f, o) => `<select data-inpick="${f.id}"><option value="">${esc(T.choose)}</option>${(o || []).map((x) => `<option value="${esc(x.value)}" data-uom="${x.uom === "KGM" ? "KGM" : ""}">${esc(x.label)}</option>`).join("")}</select>
      <div class="m-row" style="margin-top:8px" hidden data-coderow="${f.id}"><input data-incode="${f.id}" placeholder="${esc(T.lotcode)}"></div>
      <div class="m-row" style="margin-top:8px"><input data-inqty="${f.id}" inputmode="decimal" placeholder="${esc(T.qty)} (${esc(T.kg)})">
        <button type="button" class="m-btn scan" data-scanlot="${f.id}" title="${esc(T.lotcode)}"><i class="fa-solid fa-camera"></i></button>
        <button type="button" class="m-btn" data-addlot="${f.id}" aria-label="${esc(T.add)}"><i class="fa-solid fa-plus"></i></button></div>
      <div data-cam="${f.id}"></div><div class="m-lotrows" data-lotrows="${f.id}"></div>`,
    // sadonkorjuu: lohko, päivä ja erä (pakollinen, käyttäjä antaa; lajike tulee tuotteesta)
    harvest: (f, o) => `<select data-hfield="${f.id}">${(o || []).map((x) => `<option value="${x.value}">${esc(x.label)}${x.sub ? " · " + esc(x.sub) : ""}</option>`).join("")}</select>
      <div class="m-row" style="margin-top:8px"><input type="date" data-hdate="${f.id}" value="${new Date().toISOString().slice(0, 10)}"><input data-hlot="${f.id}" placeholder="${esc(T.lot)} *" maxlength="20" autocapitalize="characters"></div>`,
    best_before: (f) => { const d = new Date(Date.now() + (f.days || 5) * 864e5); return `<input type="date" data-plain="${f.id}" value="${d.toISOString().slice(0, 10)}">`; },
    temperature: (f) => `<div class="m-row"><input data-plain="${f.id}" inputmode="decimal" placeholder="4.0"><span style="flex:0 0 auto">°C</span></div>`,
    quality: (f) => `<div class="m-row"><input data-brix="${f.id}" inputmode="decimal" placeholder="${esc(T.brix)}"><select data-class="${f.id}"><option>Extra</option><option selected>I</option><option>II</option></select></div>`,
    crates: (f) => `<input data-plain="${f.id}" inputmode="numeric" placeholder="0">`,
    // haarautuvassa prosessissa monta seuraavaa toimijaa: valitaan itse (ei oletusta)
    destination: (f, o) => `<select data-plain="${f.id}">${(o || []).length > 1 && !(o || []).some((x) => x.default) ? `<option value="">${esc(T.choose)}</option>` : ""}${(o || []).map((x) => `<option value="${x.value}" ${x.default ? "selected" : ""}>${esc(x.label)} · ${esc(x.sub || "")}</option>`).join("")}</select>`,
    lot_data: (f) => f.input === "date" ? `<input type="date" data-plain="${f.id}" value="${new Date().toISOString().slice(0, 10)}">`
      : `<input data-plain="${f.id}" ${f.input === "number" ? 'inputmode="decimal"' : ""}>`,
    biz_tx: (f) => `<input data-plain="${f.id}" placeholder="DA-…">`,
    gps: (f) => `<div class="m-row"><input data-plain="${f.id}" placeholder="lat,lon"><button type="button" class="m-btn" data-gps="${f.id}"><i class="fa-solid fa-location-crosshairs"></i></button></div>`,
    note: (f) => `<textarea data-plain="${f.id}" rows="2"></textarea>`,
  };

  // Palvelimen vastaus JSONina; vanhentunut istunto (kirjautumissivu, 403) ja verkkovirhe omina viesteinään.
  async function getJSON(url, init) {
    let r;
    try { r = await fetch(url, init); } catch (e) { return { ok: false, error: T.failed, errors: [T.failed] }; }
    if (r.redirected || r.status === 403) return { ok: false, error: T.expired, errors: [T.expired] };
    try { return await r.json(); } catch (e) { return { ok: false, error: T.failed, errors: [T.failed] }; }
  }

  async function open(id) {
    const s = SCREENS.find((x) => x.id === id);
    state = { s, codes: {}, lotpick: {}, lots: {} };
    body.innerHTML = `<div class="m-empty"><i class="fa-solid fa-spinner fa-spin"></i></div>`;
    const opts = await getJSON(`/m/screen/${id}/options/`);
    if (opts.error) {
      body.innerHTML = `<div class="m-err">${esc(opts.error)}</div><button class="m-btn" id="mback"><i class="fa-solid fa-arrow-left"></i> ${esc(T.back)}</button>`;
      document.getElementById("mback").onclick = home; return;
    }
    body.innerHTML = `<div class="m-title"><button id="mback" aria-label="${esc(T.back)}"><i class="fa-solid fa-arrow-left"></i></button><b>${esc(s.title)}</b></div>
      ${s.help ? `<div class="m-help">${esc(s.help)}</div>` : ""}<div id="merr"></div>
      ${s.fields.map((f) => f.type === "info" ? R.info(f) : f.type === "new_sscc" ? R.new_sscc(f) : `<div class="m-field"><label><i class="fa-solid ${f.icon}"></i> ${esc(f.label)} ${f.required ? `<em>${esc(T.required)}</em>` : ""}</label>${(R[f.type] || (() => ""))(f, opts[f.id], opts)}</div>`).join("")}
      <button class="m-btn pri" id="msave"><i class="fa-solid fa-check"></i> ${esc(T.save)}</button>`;
    document.getElementById("mback").onclick = home;
    document.getElementById("msave").onclick = save;
    wire();
  }

  function renderSel(fid) {
    const box = body.querySelector(`[data-sel="${fid}"]`);
    const arr = state.codes[fid] || [];
    box.innerHTML = arr.map((c, i) => `<span class="mono">${esc(c.replace("https://id.gs1.org/00/", "(00)"))}<button data-rm="${fid}" data-i="${i}" aria-label="${esc(T.remove)}">✕</button></span>`).join("");
    body.querySelectorAll(`[data-pick="${fid}"]`).forEach((b) => b.classList.toggle("on", arr.includes(b.dataset.v)));
  }
  function addCode(fid, raw) {
    const f = state.s.fields.find((x) => x.id === fid);
    const v = parseCode(raw);
    if (!v) return;
    state.codes[fid] = state.codes[fid] || [];
    if (!f.multiple) state.codes[fid] = [];
    if (!state.codes[fid].includes(v)) state.codes[fid].push(v);
    renderSel(fid);
  }

  // lavalle lisätyt erärivit (erä + kg); vasta Kirjaa luo lavatunnisteen ja sanomat
  function renderLots(fid) {
    const rows = state.lots[fid] || [];
    body.querySelector(`[data-lotrows="${fid}"]`).innerHTML = rows.map((r, i) => `<div class="m-lotrow"><i class="fa-solid fa-basket-shopping"></i>
      <span>${esc(r.label)}</span><b>${esc(r.qty)} ${esc(r.uom === "" ? T.pcs : T.kg)}</b><button type="button" data-rmlot="${fid}" data-i="${i}" aria-label="${esc(T.remove)}">✕</button></div>`).join("");
  }
  function addLot(fid) {
    const sel = body.querySelector(`[data-inpick="${fid}"]`), code = body.querySelector(`[data-incode="${fid}"]`),
      qty = body.querySelector(`[data-inqty="${fid}"]`);
    const raw = (code.value || "").trim();
    if (!(sel.value || raw)) { sel.focus(); return; }
    if (!qty.value.trim()) { qty.focus(); return; }
    // yksikkö tuotteen pakkaustasosta: irtotavara kiloina, pakkaukset kappaleina (lavalapusta luettu erä: kilot)
    const row = raw ? { key: "", code: raw, label: raw, qty: qty.value.trim(), uom: "KGM" }
      : { key: sel.value, code: "", label: sel.selectedOptions[0].textContent, qty: qty.value.trim(), uom: sel.selectedOptions[0].dataset.uom };
    (state.lots[fid] = state.lots[fid] || []).push(row);
    sel.value = ""; code.value = ""; qty.value = "";
    renderLots(fid);
  }

  // määrän paikkateksti yksikön kanssa (harmaana kentässä): irtotavara kg, pakkaukset kpl
  function qtyLabel(uom) { return uom ? `${T.qty} (${uom === "KGM" ? T.kg : T.pcs})` : T.qty; }
  function setQtyUnit(fid, uom) { const q = body.querySelector(`[data-qty="${fid}"]`); if (q) q.placeholder = qtyLabel(uom); }

  function wire() {
    body.onclick = (ev) => {
      const t = ev.target.closest("button");
      if (!t) return;
      if (t.dataset.pick) {
        const fid = t.dataset.pick, arr = state.codes[fid] || [];
        if (arr.includes(t.dataset.v)) { state.codes[fid] = arr.filter((x) => x !== t.dataset.v); renderSel(fid); } else addCode(fid, t.dataset.v);
      } else if (t.dataset.addcode) {
        const inp = body.querySelector(`[data-in="${t.dataset.addcode}"]`);
        addCode(t.dataset.addcode, inp.value); inp.value = "";
      } else if (t.dataset.rm) {
        state.codes[t.dataset.rm].splice(+t.dataset.i, 1); renderSel(t.dataset.rm);
      } else if (t.dataset.scan) {
        startScan((v) => addCode(t.dataset.scan, v), body.querySelector(`[data-cam="${t.dataset.scan}"]`));
      } else if (t.dataset.addlot) {
        addLot(t.dataset.addlot);
      } else if (t.dataset.rmlot) {
        state.lots[t.dataset.rmlot].splice(+t.dataset.i, 1); renderLots(t.dataset.rmlot);
      } else if (t.dataset.scanlot) {
        const fid = t.dataset.scanlot;
        body.querySelector(`[data-coderow="${fid}"]`).hidden = false;   // lavalapun koodi käsin tai kameralla
        startScan((v) => { body.querySelector(`[data-incode="${fid}"]`).value = v; body.querySelector(`[data-inqty="${fid}"]`).focus(); }, body.querySelector(`[data-cam="${fid}"]`));
      } else if (t.dataset.lotpick) {
        const fid = t.dataset.lotpick;
        body.querySelectorAll(`[data-lotpick="${fid}"]`).forEach((b) => b.classList.toggle("on", b === t));
        state.lotpick[fid] = { lotkey: t.dataset.key, gtin: t.dataset.gtin };
        setQtyUnit(fid, t.dataset.uom === "KGM" ? "KGM" : "H87");
      } else if (t.dataset.gps) {
        const inp = body.querySelector(`[data-plain="${t.dataset.gps}"]`);
        navigator.geolocation && navigator.geolocation.getCurrentPosition((p) => inp.value = `${p.coords.latitude.toFixed(5)},${p.coords.longitude.toFixed(5)}`);
      }
    };
    body.querySelectorAll("[data-in]").forEach((inp) => inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addCode(inp.dataset.in, inp.value); inp.value = ""; } }));
    body.querySelectorAll("[data-inqty]").forEach((inp) => inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addLot(inp.dataset.inqty); } }));
    // rasiamäärä kiloista, kun pakkauksen nettopaino tunnetaan (käyttäjä voi korjata)
    const packCalc = () => body.querySelectorAll("[data-pack]").forEach((sel) => {
      const net = +(sel.selectedOptions[0]?.dataset.net || 0), out = body.querySelector(`[data-packqty="${sel.dataset.pack}"]`);
      const kg = parseFloat((body.querySelector("[data-qty]")?.value || "").replace(",", "."));
      if (out && net && kg > 0 && !out.dataset.touched) out.value = Math.floor(kg * 1000 / net);
    });
    body.querySelectorAll("[data-qty], [data-pack]").forEach((el) => el.addEventListener(el.tagName === "SELECT" ? "change" : "input", packCalc));
    body.querySelectorAll("[data-packqty]").forEach((el) => el.addEventListener("input", () => { el.dataset.touched = "1"; }));
    body.querySelectorAll("select[data-gtin]").forEach((sel) => sel.addEventListener("change", () => {
      setQtyUnit(sel.dataset.gtin, sel.value ? sel.selectedOptions[0].dataset.uom : null);
    }));
    body.querySelectorAll("[data-inpick]").forEach((sel) => sel.addEventListener("change", () => {
      const o = sel.selectedOptions[0], inp = body.querySelector(`[data-inqty="${sel.dataset.inpick}"]`);
      if (inp) inp.placeholder = `${T.qty} (${o && o.value && o.dataset.uom === "" ? T.pcs : T.kg})`;
    }));
    body.querySelectorAll("[data-inpick]").forEach((sel) => sel.addEventListener("change", () => {
      if (sel.value) body.querySelector(`[data-incode="${sel.dataset.inpick}"]`).value = "";
    }));
  }

  function collect() {
    const data = {};
    for (const f of state.s.fields) {
      const q = (sel) => body.querySelector(sel);
      switch (f.type) {
        case "scan_sscc": {
          const pending = q(`[data-in="${f.id}"]`)?.value; if (pending) addCode(f.id, pending);
          data[f.id] = state.codes[f.id] || []; break;
        }
        case "new_sscc": data[f.id] = "auto"; break;
        case "product_qty": {
          const lp = state.lotpick[f.id];
          const g = lp ? lp.gtin : q(`[data-gtin="${f.id}"]`)?.value;
          const qty = q(`[data-qty="${f.id}"]`)?.value;
          data[f.id] = g || qty ? { gtin: g, qty, lot: q(`[data-lot="${f.id}"]`)?.value || "", lotkey: lp ? lp.lotkey : "" } : null;
          break;
        }
        case "input_lots": {
          // valittu mutta plussalla lisäämätön erä otetaan mukaan
          const sel = q(`[data-inpick="${f.id}"]`), code = q(`[data-incode="${f.id}"]`), qty = q(`[data-inqty="${f.id}"]`);
          if ((sel?.value || code?.value.trim()) && qty?.value.trim()) addLot(f.id);
          data[f.id] = (state.lots[f.id] || []).map((r) => ({ key: r.key, code: r.code, qty: r.qty }));
          break;
        }
        case "pack_into": {
          const g = q(`[data-pack="${f.id}"]`)?.value, n = q(`[data-packqty="${f.id}"]`)?.value;
          data[f.id] = g || n ? { gtin: g, qty: n } : null; break;
        }
        case "harvest":
          data[f.id] = { field: q(`[data-hfield="${f.id}"]`)?.value, date: q(`[data-hdate="${f.id}"]`)?.value, lot: (q(`[data-hlot="${f.id}"]`)?.value || "").trim() };
          break;
        case "quality": data[f.id] = { brix: q(`[data-brix="${f.id}"]`)?.value, class: q(`[data-class="${f.id}"]`)?.value }; break;
        case "info": break;
        default: data[f.id] = q(`[data-plain="${f.id}"]`)?.value || "";
      }
    }
    return data;
  }

  async function save() {
    const btn = document.getElementById("msave");
    btn.disabled = true; btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> ${esc(T.saving)}`;
    const j = await getJSON(`/m/screen/${state.s.id}/submit/`, { method: "POST", headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" }, body: JSON.stringify(collect()) });
    if (!j.ok) {
      document.getElementById("merr").innerHTML = `<div class="m-err">${(j.errors || [T.failed]).map(esc).join("<br>")}</div>`;
      btn.disabled = false; btn.innerHTML = `<i class="fa-solid fa-check"></i> ${esc(T.save)}`;
      body.scrollTop = 0; return;
    }
    // kirjattu: takaisin alkunäyttöön, lyhyt kuittaus (mobiili toimii itsenäisesti, ei portaalin linkkejä)
    home();
    toast(T.ok);
  }

  function toast(msg) {
    const el = document.createElement("div");
    el.className = "m-toast"; el.setAttribute("role", "status");
    el.innerHTML = `<i class="fa-solid fa-check"></i> ${esc(msg)}`;
    body.prepend(el);
    setTimeout(() => el.remove(), 4000);
  }

  home();
})();

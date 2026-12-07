/* Bluupick – Copyright (c) 2026 Bluugo Oy
 * SPDX-License-Identifier: MIT */
/* Prosessirakentaja: pääprosessin tai sisäisen prosessin vaiheet järjestyksessä ja tarkistukset parametreineen.
 * Jokainen laatikko on avattava (details.fold) ja sen oikeassa yläkulmassa on ohje (info). Vaiheella on yksi toimija
 * ja yksi liiketoimintavaihe (bizStep), jotka valitaan alasvetovalikosta. */
(function () {
  const D = JSON.parse(document.getElementById("pb-data").textContent);
  const M = D.defn;
  const T = D.t;
  const RO = D.readonly;
  const MAIN = D.mode === "main";
  const LANG = D.lang;
  const root = document.getElementById("pb");
  const RT = Object.fromEntries(D.rules.map((r) => [r.type, r]));
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const L = (o) => (o && (o[LANG] || o.en || o.fi)) || "";
  const dis = RO ? "disabled" : "";
  let sel = M.steps.length ? 0 : null, dirty = false;
  let pickParty = "", pickItem = "";   // osallisten valinta: toimija -> sen tuotteet -> Lisää rivi
  const saveBtn = document.getElementById("pbsave");
  // tallentamaton muutos näkyy tallennuspainikkeessa
  function markDirty(on) {
    dirty = on;
    if (saveBtn) { saveBtn.classList.toggle("pulse", on); saveBtn.title = on ? T.unsaved : ""; }
  }

  function langInputs(path, obj) {
    return `<div class="langs">${D.langs.map((lg) => `<span>${lg.toUpperCase()}</span><input type="text" data-l="${path}" data-lg="${lg}" value="${esc((obj || {})[lg] || "")}" ${dis}>`).join("")}</div>`;
  }
  function checks(path, map, cur) {
    cur = cur || [];
    return `<div class="pb-chk">${Object.entries(map).map(([k, v]) => `<label class="chk"><input type="checkbox" data-m="${path}" value="${esc(k)}" ${cur.includes(k) ? "checked" : ""} ${dis}> ${esc(v)}</label>`).join("")}</div>`;
  }
  function opts(map, cur, empty) {
    return (empty ? `<option value="">${esc(empty)}</option>` : "") + Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
  }
  const stepMap = () => Object.fromEntries(M.steps.map((s) => [s.key, L(s.name) || s.key]));
  const PARTY = Object.fromEntries(D.parties.map((p) => [p.gln, p]));
  const foldOpen = window.foldOpen || ((id, def) => def);
  const P = "pb";   // laatikoiden id:t: auki/kiinni muistetaan selaimessa

  // avattava vakiolaatikko: otsikko, oikeassa yläkulmassa ohje, sisältö
  function box(id, icon, title, info, body, badge) {
    return `<details class="card fold" data-keep id="${P}-${id}" ${foldOpen(`${P}-${id}`, true) ? "open" : ""}>
      <summary><span class="fold-t"><h2><i class="fa-solid ${icon}"></i> ${esc(title)}</h2></span>${badge ? `<span class="pill">${esc(badge)}</span>` : ""}</summary>
      ${infoBtn(title, info)}
      <div class="fold-b">${body}</div></details>`;
  }
  function infoBtn(title, info) {
    return `<div class="box-tools"><button type="button" class="info-btn" data-title="${esc(title)}" data-info="${esc(info)}" title="${esc(T.what)}"><i class="fa-solid fa-circle-info"></i></button></div>`;
  }

  const hint = (h) => (h ? `<span class="hint">${esc(h)}</span>` : "");

  // ---------------------------------------------------------- piirto
  function render() {
    const steps = `${RO ? "" : `<div class="toolbar" style="margin:0 0 8px"><button class="btn sm" type="button" data-act="add-step"><i class="fa-solid fa-plus"></i> ${esc(T.add_step)}</button></div>`}
      <p class="muted small" style="margin-top:0">${esc(T.match)}</p>
      <div class="pb-chain">${M.steps.length ? M.steps.map(stepCard).join(`<i class="fa-solid fa-chevron-right pb-arrow"></i>`) : `<div class="empty small">${esc(T.empty)}</div>`}</div>
      ${M.steps.length > 1 ? `<h3 style="margin:4px 0 2px"><i class="fa-solid fa-route"></i> ${esc(T.route)}</h3><p class="muted small" style="margin:0 0 6px">${esc(T.route_hint)}</p>
        <div class="pb-route" id="pb-route">${M.steps.map((s, i) => `<div class="fg-n ${sel === i ? "sel" : ""}" data-key="${esc(s.key)}" data-i="${i}" style="--c:${esc(s.color || "#3987e5")}" title="${esc(L(s.name) || s.key)}"><i class="fa-solid ${esc(s.icon || "fa-circle")}"></i><span>${esc(L(s.name) || s.key)}</span></div>`).join("")}</div>` : ""}`;
    const cur = M.steps[sel];
    const rules = `${RO ? "" : `<div class="toolbar" style="margin:0 0 10px"><select data-act="rule-type" aria-label="${esc(T.add_rule)}">${D.rules.map((r) => `<option value="${r.type}">${esc(r.label)}</option>`).join("")}</select>
        <button class="btn sm" type="button" data-act="add-rule"><i class="fa-solid fa-plus"></i> ${esc(T.add_rule)}</button></div>`}
      <p class="muted small" style="margin-top:0">${esc(T.rules_hint)}</p>
      <div class="pb-rules">${M.rules.map(ruleRow).join("") || `<div class="empty small">${esc(T.no_rules)}</div>`}</div>`;
    root.innerHTML = `
      <div class="grid g12" style="align-items:start">
        ${general()}
        <div class="grid">
          ${box("steps", "fa-timeline", T.steps, T.info_steps, steps, String(M.steps.length))}
          ${box("step", cur ? cur.icon || "fa-circle" : "fa-circle", cur ? `${T.step}: ${L(cur.name) || cur.key}` : T.step, T.info_step, stepProps())}
        </div>
      </div>
      <div style="margin-top:16px">${box("rules", "fa-shield-halved", T.rules, T.info_rules, rules, String(M.rules.length))}</div>`;
    const g = document.getElementById("pb-route");
    if (g && window.flowGraph) window.flowGraph(g, routeEdges());
  }

  // reitti: sama sääntö kuin palvelimella ja prosessikuvassa (flow_graph.js)
  const nextOf = (i) => window.flowNext(M.steps, i);
  const routeEdges = () => window.flowEdges(M.steps);
  // viivojen värit: värivalinta jokaiseen seuraavaan vaiheeseen (valinnaisen reitin korostus), – palauttaa oletuksen
  function lineColors(i, s, dis) {
    const nx = nextOf(i);
    if (!nx.length) return "";
    const nc = s.next_colors || {};
    return `<div class="row"><label>${esc(T.line_color)}</label><div class="pb-lines">${nx.map((k) => `<span class="pb-line"><i class="fa-solid fa-arrow-right"></i> ${esc(stepMap()[k] || k)}
      <input type="color" data-nc="${esc(k)}" value="${esc(nc[k] || "#00bdf3")}" ${nc[k] ? "" : 'class="dflt"'} ${dis}>
      ${nc[k] && !RO ? `<button type="button" class="x" data-act="nc-reset" data-k="${esc(k)}" title="${esc(T.line_default)}">–</button>` : ""}</span>`).join("")}</div>${hint(T.line_color_hint)}</div>`;
  }

  function general() {
    return box("general", "fa-sitemap", T.general, T.info_general, `
      <div class="row"><label>${esc(T.name)}</label>${langInputs("name", M.name)}</div>
      <div class="row"><label>${esc(T.desc)}</label>${langInputs("description", M.description)}</div>
      <div class="row"><label>${esc(T.participants)}</label>${partyRows()}</div>`);
  }

  // osalliset riveinä: toimija + sen tuote (tai pelkkä toimija). Rivi, jolla on prosessissa EPCIS-sanomia, on lukittu.
  const USE = D.usage || { items: {}, parties: {} };
  const ITEM = Object.fromEntries(D.items.map((i) => [i.gtin, i]));
  function rows() {
    const parts = M.participants || [], items = M.items || [];
    const out = [];
    parts.forEach((g) => {
      const own = items.filter((t) => (ITEM[t] || {}).owner === g);
      if (own.length) own.forEach((t) => out.push({ gln: g, gtin: t }));
      else out.push({ gln: g, gtin: "" });
    });
    items.filter((t) => !parts.includes((ITEM[t] || {}).owner)).forEach((t) => out.push({ gln: (ITEM[t] || {}).owner || "", gtin: t }));
    return out;
  }
  function partyRows() {
    const free = D.items.filter((i) => i.owner === pickParty && !(M.items || []).includes(i.gtin));
    const pick = RO ? "" : `<div class="pb-pick">
      <select data-act="pick-party" aria-label="${esc(T.th_party)}"><option value="">${esc(T.pick_party)}</option>${D.parties.map((p) => `<option value="${esc(p.gln)}" ${p.gln === pickParty ? "selected" : ""}>${esc(p.name)} · ${esc(p.stage)}</option>`).join("")}</select>
      <select data-act="pick-item" aria-label="${esc(T.th_product)}" ${pickParty ? "" : "disabled"}><option value="">${esc(pickParty && !free.length ? T.no_free_items : T.party_only)}</option>${free.map((i) => `<option value="${esc(i.gtin)}" ${i.gtin === pickItem ? "selected" : ""}>${esc(i.label)}</option>`).join("")}</select>
      <button class="btn sm" type="button" data-act="add-row" ${pickParty ? "" : "disabled"}><i class="fa-solid fa-plus"></i> ${esc(T.add_row)}</button></div>`;
    const rs = rows();
    const body = rs.length ? `<div class="tbl pb-rows"><table><thead><tr><th>${esc(T.th_party)}</th><th>${esc(T.th_product)}</th><th></th></tr></thead><tbody>${rs.map((r) => {
      const n = r.gtin ? USE.items[r.gtin] : USE.parties[r.gln];
      const p = PARTY[r.gln];
      const del = RO ? "" : n ? `<span class="muted small" title="${esc(T.row_locked)}"><i class="fa-solid fa-lock"></i> ${n} ${esc(T.events_short)}</span>`
        : `<button class="btn sm ghost" type="button" data-act="del-row" data-gln="${esc(r.gln)}" data-gtin="${esc(r.gtin)}" title="${esc(T.remove)}"><i class="fa-solid fa-xmark"></i></button>`;
      return `<tr><td>${esc(p ? p.name : r.gln)}</td><td>${r.gtin ? esc((ITEM[r.gtin] || {}).label || r.gtin) : `<span class="muted">${esc(T.party_only)}</span>`}</td><td class="num">${del}</td></tr>`;
    }).join("")}</tbody></table></div>` : `<p class="muted small" style="margin:6px 0 0">${esc(T.no_rows)}</p>`;
    return pick + body + (rs.some((r) => (r.gtin ? USE.items[r.gtin] : USE.parties[r.gln])) && !RO ? `<span class="hint">${esc(T.row_locked)}</span>` : "");
  }

  // vaiheen toimija: valittu toimija, vanhassa mallissa toimijan vaihe
  const stepWho = (s) => (s.party ? (PARTY[s.party] || {}).name || s.party : (s.stages || []).map((x) => D.stages[x] || x).join(", "));

  function stepCard(s, i) {
    const who = stepWho(s);
    const sub = `${esc(D.kinds[s.kind] || s.kind)}${who ? " · " + esc(who) : ""}`;
    return `<div class="pb-step ${sel === i ? "sel" : ""} ${s.required === false ? "opt" : ""}" data-i="${i}" ${RO ? "" : `draggable="true" title="${esc(T.drag)}"`} style="--c:${esc(s.color || "#3987e5")}">
      <i class="fa-solid ${esc(s.icon || "fa-circle")}"></i><b>${esc(L(s.name) || s.key)}</b><small>${sub}</small>
      <small>${esc((s.biz_steps || []).map((b) => D.biz_steps[b] || b).join(", ") || T.any_bizstep)}</small>
      ${(s.next || []).length ? `<small class="pb-next"><i class="fa-solid fa-code-branch"></i> ${esc(nextOf(i).map((k) => stepMap()[k] || k).join(", "))}</small>` : ""}
      ${RO ? "" : `<span class="pb-move"><button type="button" data-act="left" data-i="${i}" title="${esc(T.left)}"><i class="fa-solid fa-chevron-left"></i></button><button type="button" data-act="right" data-i="${i}" title="${esc(T.right)}"><i class="fa-solid fa-chevron-right"></i></button><button type="button" data-act="del-step" data-i="${i}" title="${esc(T.remove)}"><i class="fa-solid fa-xmark"></i></button></span>`}
    </div>`;
  }

  function stepProps() {
    const s = M.steps[sel];
    if (!s) return `<p class="muted small" style="margin:0">${esc(T.select)}</p>`;
    const stage = s.party ? (PARTY[s.party] || {}).st : null;
    // vaiheeseen sidotut mobiilinäytöt
    const scr = D.screens.filter((x) => x.model === M.code && x.step === s.key);
    const old = MAIN && !s.party && (s.stages || []).length;
    const parties = Object.fromEntries(D.parties.map((p) => [p.gln, `${p.name} · ${p.stage}`]));
    return `<div class="row"><label>${esc(T.name)}</label>${langInputs("step.name", s.name)}</div>
      <div class="grid g2">
        ${MAIN ? `<div class="row"><label>${esc(T.party)}</label><select data-s="party" ${dis}>${opts(parties, s.party || "", T.any_party)}</select>
          ${hint(old ? `${T.old_stage}: ${stepWho(s)}` : T.party_hint)}</div>` : ""}
        <div class="row"><label>${esc(T.bizstep)}</label><select data-s="biz_step" ${dis}>${opts(D.biz_steps, (s.biz_steps || [])[0] || "", T.any_bizstep)}</select>
          ${hint((s.biz_steps || []).length > 1 ? `${T.many_bizsteps}: ${s.biz_steps.map((b) => D.biz_steps[b] || b).join(", ")}` : T.bizstep_hint)}</div>
        ${MAIN ? `<div class="row"><label>${esc(T.kind)}</label><select data-s="kind" ${dis}>${opts(D.kinds, s.kind)}</select>${hint(T.kind_hint)}</div>` : ""}
        <div class="row"><label>${esc(T.key)}</label><input type="text" data-s="key" value="${esc(s.key)}" ${dis}>${hint(T.key_hint)}</div>
        <div class="row"><label>${esc(T.icon)}</label><button type="button" class="btn ghost pb-iconbtn" data-act="icon-pick" ${dis}><i class="fa-solid ${esc(s.icon || "fa-circle")}" style="color:${esc(s.color || "#3987e5")}"></i> <span class="mono small">${esc(s.icon || "fa-circle")}</span></button>${hint(T.icon_hint)}</div>
        <div class="row"><label>${esc(T.color)}</label><input type="color" data-s="color" value="${esc(s.color || "#3987e5")}" ${dis}></div>
      </div>
      ${M.steps.length > 1 ? `<div class="row"><label>${esc(T.next)}</label>${checks("step.next", Object.fromEntries(M.steps.filter((x) => x.key !== s.key).map((x) => [x.key, L(x.name) || x.key])), s.next)}
        ${hint((s.next || []).length ? T.next_hint : `${T.next_default}: ${nextOf(sel).map((k) => stepMap()[k] || k).join(", ") || T.none}. ${T.next_hint}`)}</div>
      ${lineColors(sel, s, dis)}` : ""}
      <div class="row"><label>${esc(T.etypes)}</label>${checks("step.event_types", D.event_types, s.event_types)}</div>
      <label class="chk"><input type="checkbox" data-s="required" ${s.required !== false ? "checked" : ""} ${dis}> ${esc(T.required)}</label>
      ${MAIN ? `<label class="chk"><input type="checkbox" data-s="consumer_visible" ${s.consumer_visible ? "checked" : ""} ${dis}> ${esc(T.consumer)}</label>
        ${s.consumer_visible ? `<div class="row"><label>${esc(T.consumer_label)}</label>${langInputs("step.consumer_label", s.consumer_label)}</div>` : ""}` : ""}
      <h3 style="margin-top:14px"><i class="fa-solid fa-mobile-screen-button"></i> ${esc(T.screens)}</h3>
      <div>${scr.length ? scr.map((x) => `<a class="tag" href="/m/builder/?role=${esc(x.role)}&screen=${x.id}" style="border-color:${esc(x.color)}"><i class="fa-solid ${esc(x.icon)}"></i> ${esc(x.title)}</a>`).join("") : `<span class="muted small">${esc(T.no_screens)}</span>`}</div>
      ${MAIN && !RO && D.can_builder ? `<form method="post" action="/m/builder/new/" style="margin-top:8px"><input type="hidden" name="csrfmiddlewaretoken" value="${esc(document.body.dataset.csrf)}">
        <input type="hidden" name="model" value="${esc(M.code)}"><input type="hidden" name="step" value="${esc(s.key)}">
        <button class="btn sm ghost" ${dirty ? `disabled title="${esc(T.save_first)}"` : ""}><i class="fa-solid fa-plus"></i> ${esc(T.new_screen)}</button>
        ${dirty ? `<span class="muted small">${esc(T.save_first)}</span>` : ""}</form>` : ""}`;
  }

  function paramInput(i, p, v) {
    const a = `data-r="${i}" data-p="${p.name}" ${dis}`;
    if (v === undefined || v === null) v = p.default;
    switch (p.kind) {
      case "step": return `<select ${a}>${opts(stepMap(), v, T.none)}</select>`;
      case "steps": return `<div class="pb-chk">${Object.entries(stepMap()).map(([k, n]) => `<label class="chk"><input type="checkbox" ${a} data-multi="1" value="${esc(k)}" ${(v || []).includes(k) ? "checked" : ""}> ${esc(n)}</label>`).join("")}</div>`;
      case "stage": return `<select ${a}>${opts(D.stages, v, T.none)}</select>`;
      case "bizstep": return `<select ${a}>${opts(D.biz_steps, v, T.none)}</select>`;
      case "bizsteps": return `<div class="pb-chk">${Object.entries(D.biz_steps).map(([k, n]) => `<label class="chk"><input type="checkbox" ${a} data-multi="1" value="${esc(k)}" ${(v || []).includes(k) ? "checked" : ""}> ${esc(n)}</label>`).join("")}</div>`;
      case "ilmd": {   // erätietokentät pudotusvalikosta: valitut siruina, × poistaa
        const cur = v || [];
        const lbl = Object.fromEntries((D.ilmd || []).map((o) => [o.key, o.label]));
        const chips = cur.map((k) => `<span class="tag pb-chip" title="${esc(k)}">${esc(lbl[k] || k)} <span class="mono muted">${esc(k)}</span>${RO ? "" : ` <button type="button" data-act="ilmd-del" data-i="${i}" data-p="${p.name}" data-k="${esc(k)}" aria-label="${esc(T.remove)}">×</button>`}</span>`).join("");
        const free = (D.ilmd || []).filter((o) => !cur.includes(o.key));
        return `<div class="pb-chips">${chips}</div>${RO ? "" : `<select data-ilmd="1" data-r="${i}" data-p="${p.name}"><option value="">${esc(T.ilmd_add)}</option>${free.map((o) => `<option value="${esc(o.key)}">${esc(o.label ? `${o.label} – ${o.key}` : o.key)}</option>`).join("")}<option value="__other">${esc(T.ilmd_other)}</option></select>`}`;
      }
      case "list": return `<input type="text" ${a} data-list="1" value="${esc((v || []).join(", "))}" placeholder="${esc(p.example)}">`;
      case "number": return `<input type="number" step="any" ${a} value="${v ?? ""}" placeholder="${esc(p.example)}">`;
      default: return `<input type="text" ${a} value="${esc(v ?? "")}" placeholder="${esc(p.example)}">`;
    }
  }

  // tarkistuksen ohje: mitä se tarkistaa ja mitä kuhunkin kenttään kirjoitetaan
  function ruleInfo(t) {
    const ps = t.params.map((p) => `${p.label}: ${p.hint}`).join("\n");
    return `${t.help}\n\n${ps || T.no_params}\n\n${T.severity}: ${T.sev_info}`;
  }

  function ruleRow(r, i) {
    const t = RT[r.rule_type];
    if (!t) return `<div class="pb-rule"><b class="mono">${esc(r.rule_type)}</b></div>`;
    return `<div class="pb-rule">
      <div class="pb-rule-h"><i class="fa-solid ${esc(t.icon)}"></i><b>${esc(t.label)}</b>
        <button type="button" class="info-btn pb-info" data-title="${esc(t.label)}" data-info="${esc(ruleInfo(t))}" title="${esc(T.what)}"><i class="fa-solid fa-circle-info"></i></button><span class="mono muted small">${esc(r.key)}</span><span class="spacer"></span>
        <label class="small">${esc(T.severity)} <select data-r="${i}" data-f="severity" ${dis}>${opts({ warn: T.sev_warn, fail: T.sev_fail }, r.severity || "warn")}</select></label>
        ${MAIN ? `<label class="chk small"><input type="checkbox" data-r="${i}" data-f="public" ${r.public !== false ? "checked" : ""} ${dis}> ${esc(T.public)}</label>` : ""}
        ${RO ? "" : `<button class="btn sm ghost" type="button" data-act="del-rule" data-i="${i}" title="${esc(T.remove)}"><i class="fa-solid fa-xmark"></i></button>`}</div>
      <p class="muted small">${esc(t.help)}</p>
      ${t.params.length ? `<div class="grid g2">${t.params.map((p) => `<div class="row"><label>${esc(p.label)}</label>${paramInput(i, p, (r.params || {})[p.name])}${hint(p.hint)}</div>`).join("")}</div>`
        : `<p class="muted small" style="margin:0"><i class="fa-solid fa-circle-check"></i> ${esc(T.no_params)}</p>`}
    </div>`;
  }

  // ---------------------------------------------------------- muokkaus
  function uniq(base, list) {
    let k = base, n = 2;
    while (list.some((x) => x.key === k)) k = `${base}${n++}`;
    return k;
  }
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    const card = e.target.closest(".pb-step");
    if (b && b.tagName === "BUTTON") {
      const i = +b.dataset.i;
      const act = b.dataset.act;
      if (act === "nc-reset") {
        const s = M.steps[sel]; if (s && s.next_colors) delete s.next_colors[b.dataset.k];
        markDirty(true); render(); return;
      }
      if (act === "add-step") {
        const key = uniq("step", M.steps);
        M.steps.push({ key, name: { fi: "Uusi vaihe", en: "New step", sv: "Nytt steg", de: "Neuer Schritt" }, kind: "other", icon: "fa-circle", color: "#3987e5",
          party: "", stages: [], biz_steps: [], event_types: [], next: [], next_colors: {}, required: true, consumer_visible: false, consumer_label: {} });
        sel = M.steps.length - 1;
      } else if (act === "left" && i > 0) { [M.steps[i - 1], M.steps[i]] = [M.steps[i], M.steps[i - 1]]; sel = i - 1; }
      else if (act === "right" && i < M.steps.length - 1) { [M.steps[i + 1], M.steps[i]] = [M.steps[i], M.steps[i + 1]]; sel = i + 1; }
      else if (act === "del-step") {
        const gone = M.steps[i].key;
        M.steps.splice(i, 1);
        M.steps.forEach((x) => { x.next = (x.next || []).filter((k) => k !== gone); if (x.next_colors) delete x.next_colors[gone]; });   // pois myös haaroista
        sel = M.steps.length ? Math.min(i, M.steps.length - 1) : null;
      }
      else if (act === "add-row") {
        if (!pickParty) return;
        if (!(M.participants || []).includes(pickParty)) M.participants = [...(M.participants || []), pickParty];
        if (pickItem && !(M.items || []).includes(pickItem)) M.items = [...(M.items || []), pickItem];
        pickItem = "";
      } else if (act === "del-row") {
        const g = b.dataset.gln, t = b.dataset.gtin;
        if (t ? USE.items[t] : USE.parties[g]) return;   // sanomia: ei poistoa
        if (t) M.items = (M.items || []).filter((x) => x !== t);
        else {   // pelkkä toimija pois -> pois myös vaiheiden toimijoista
          M.participants = (M.participants || []).filter((x) => x !== g);
          M.steps.forEach((x) => { if (x.party === g) x.party = ""; });
        }
      }
      else if (act === "icon-pick") { openIcons(); return; }
      else if (act === "ilmd-del") {
        const r = M.rules[i];
        r.params = r.params || {};
        const cur = r.params[b.dataset.p] ?? (RT[r.rule_type].params.find((x) => x.name === b.dataset.p) || {}).default ?? [];
        r.params[b.dataset.p] = cur.filter((x) => x !== b.dataset.k);
      }
      else if (act === "add-rule") {
        const type = root.querySelector("[data-act=rule-type]").value;
        M.rules.push({ key: uniq(type.replace(/_/g, "-").slice(0, 20), M.rules), rule_type: type, params: {}, severity: "warn", public: true });
      } else if (act === "del-rule") M.rules.splice(i, 1);
      else return;
      markDirty(true);
      render();
      e.stopPropagation();
      return;
    }
    const rn = e.target.closest(".fg-n");
    if (card || rn) { sel = +(card || rn).dataset.i; render(); }
  });

  function onInput(e, final) {
    const t = e.target;
    if (RO || !t.matches("input,select")) return;
    if (t.dataset.ilmd) {
      if (!final || !t.value) return;
      let k = t.value;
      if (k === "__other") k = (window.prompt(T.ilmd_prompt) || "").trim();
      const r = M.rules[+t.dataset.r];
      r.params = r.params || {};
      const cur = r.params[t.dataset.p] ?? (RT[r.rule_type].params.find((x) => x.name === t.dataset.p) || {}).default ?? [];
      if (k && !cur.includes(k)) r.params[t.dataset.p] = [...cur, k];
      markDirty(true);
      render();
      return;
    }
    if (t.dataset.act === "pick-party") { pickParty = t.value; pickItem = ""; if (final) render(); return; }
    if (t.dataset.act === "pick-item") { pickItem = t.value; return; }
    const s = M.steps[sel];
    if (t.dataset.l) {
      const [scope, key] = t.dataset.l.includes(".") ? t.dataset.l.split(".") : [null, t.dataset.l];
      const obj = scope === "step" ? s : M;
      obj[key] = { ...(obj[key] || {}), [t.dataset.lg]: t.value };
    } else if (t.dataset.m) {
      const [scope, key] = t.dataset.m.includes(".") ? t.dataset.m.split(".") : [null, t.dataset.m];
      const obj = scope === "step" ? s : M;
      const cur = new Set(obj[key] || []);
      t.checked ? cur.add(t.value) : cur.delete(t.value);
      obj[key] = Array.from(cur);
    } else if (t.dataset.nc) {
      s.next_colors = { ...(s.next_colors || {}), [t.dataset.nc]: t.value };
      if (!final) { const g = document.getElementById("pb-route"); if (g && window.flowGraph) window.flowGraph(g, routeEdges()); }
    } else if (t.dataset.s === "party") {
      s.party = t.value;
      s.stages = [];   // toimija korvaa vanhan toimijan vaihe -rajauksen
      if (t.value && !(M.participants || []).includes(t.value)) M.participants = [...(M.participants || []), t.value];
    } else if (t.dataset.s === "biz_step") {
      s.biz_steps = t.value ? [t.value] : [];
    } else if (t.dataset.s === "key") {
      const was = s.key;
      s.key = t.value;
      M.steps.forEach((x) => {   // haarat ja viivojen värit seuraavat avainta
        x.next = (x.next || []).map((k) => (k === was ? t.value : k));
        if (x.next_colors && was in x.next_colors) { x.next_colors[t.value] = x.next_colors[was]; delete x.next_colors[was]; }
      });
    } else if (t.dataset.s) {
      s[t.dataset.s] = t.type === "checkbox" ? t.checked : t.value;
    } else if (t.dataset.r !== undefined) {
      const r = M.rules[+t.dataset.r];
      if (t.dataset.f) r[t.dataset.f] = t.type === "checkbox" ? t.checked : t.value;
      else {
        r.params = r.params || {};
        const p = t.dataset.p;
        if (t.dataset.multi) { const cur = new Set(r.params[p] || []); t.checked ? cur.add(t.value) : cur.delete(t.value); r.params[p] = Array.from(cur); }
        else if (t.dataset.list) r.params[p] = t.value.split(",").map((x) => x.trim()).filter(Boolean);
        else if (t.type === "number") r.params[p] = t.value === "" ? null : +t.value;
        else r.params[p] = t.value;
      }
    } else return;
    markDirty(true);
    if (final) render();
  }
  // vaiheiden järjestys raahaamalla: pudotus toisen vaiheen päälle siirtää vaiheen sen paikalle
  let dragFrom = null;
  root.addEventListener("dragstart", (e) => {
    const c = e.target.closest(".pb-step");
    if (!c || RO) return;
    dragFrom = +c.dataset.i;
    c.classList.add("drag");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(dragFrom));
  });
  root.addEventListener("dragover", (e) => {
    const c = e.target.closest(".pb-step");
    if (dragFrom === null || !c) return;
    e.preventDefault();
    root.querySelectorAll(".pb-step.over").forEach((x) => x !== c && x.classList.remove("over"));
    c.classList.add("over");
  });
  root.addEventListener("dragleave", (e) => { const c = e.target.closest(".pb-step"); if (c && !c.contains(e.relatedTarget)) c.classList.remove("over"); });
  root.addEventListener("drop", (e) => {
    const c = e.target.closest(".pb-step");
    if (dragFrom === null || !c) return;
    e.preventDefault();
    const to = +c.dataset.i;
    if (to !== dragFrom) {
      const [moved] = M.steps.splice(dragFrom, 1);
      M.steps.splice(to, 0, moved);
      sel = to;
      markDirty(true);
    }
    dragFrom = null;
    render();
  });
  root.addEventListener("dragend", () => { dragFrom = null; root.querySelectorAll(".pb-step.drag,.pb-step.over").forEach((x) => x.classList.remove("drag", "over")); });

  root.addEventListener("input", (e) => onInput(e, false));
  root.addEventListener("change", (e) => onInput(e, true));

  // ikonivalitsin (static/js/icon_picker.js): valinta asettaa valitun vaiheen ikonin
  function openIcons() {
    const s = M.steps[sel];
    if (!s) return;
    window.iconPicker({ icons: D.icons, title: T.icon_pick, search: T.icon_search, current: s.icon,
      onPick: (n) => { s.icon = n; markDirty(true); render(); } });
  }

  const save = document.getElementById("pbsave");
  if (save) save.addEventListener("click", async () => {
    const r = await fetch(D.save_url, { method: "POST", headers: { "X-CSRFToken": document.body.dataset.csrf, "Content-Type": "application/json" }, body: JSON.stringify(M) });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.ok) { markDirty(false); render(); window.toast && toast(T.saved); }
    else alert(j.error || T.error);
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  render();
})();

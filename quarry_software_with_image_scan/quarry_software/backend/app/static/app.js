"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let T = {}, lang = localStorage.lang || "en", token = localStorage.token || "", me = null, perms = [], tab = "owner";
let cache = {}, liveTimer = null, openTickets = [], lastDone = null;
const t = k => T[k] || k;
const can = p => perms.includes(p);
const money = n => "₹ " + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function toast(msg, bad) { const e = $("#toast"); e.textContent = msg; e.className = "show" + (bad ? " bad" : ""); clearTimeout(toast.h); toast.h = setTimeout(() => e.className = "", 3500); }
async function api(path, { method = "GET", body, form, blob, text } = {}) {
  const hdr = { ...(token ? { Authorization: "Bearer " + token } : {}) };
  if (body) hdr["Content-Type"] = "application/json";
  const r = await fetch("/api" + path, { method, headers: hdr, body: form || (body ? JSON.stringify(body) : undefined) });
  if (r.status === 401 && token) { logout(); throw new Error("Session expired"); }
  if (!r.ok) { let d = r.statusText; try { const j = await r.json(); d = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { } throw new Error(d); }
  return blob ? r.blob() : text ? r.text() : r.json();
}
async function loadLang(l) { lang = l; localStorage.lang = l; T = await (await fetch("/api/i18n/" + l)).json(); document.documentElement.lang = l; document.querySelectorAll("[data-t]").forEach(e => e.textContent = t(e.dataset.t)); $("#lang").value = l; $("#langLogin").value = l; }
function logout() { token = ""; localStorage.removeItem("token"); clearInterval(liveTimer); show(); }

$("#loginForm").onsubmit = async e => {
  e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
  try { const r = await api("/auth/login", { method: "POST", body: f }); token = r.access_token; localStorage.token = token; me = r.user; perms = r.permissions; await loadLang(me.language || lang); show(); }
  catch (x) { $("#loginErr").textContent = x.message; }
};
$("#logout").onclick = logout;
$("#lang").onchange = async e => { await loadLang(e.target.value); renderNav(); render(); };
$("#langLogin").onchange = e => loadLang(e.target.value);

async function show() {
  if (!token) { $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); return; }
  try { const r = await api("/auth/me"); me = r.user; perms = r.permissions; } catch { return; }
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#who").textContent = me.full_name + " (" + me.roles.join(", ") + ")";
  await loadMasters(); renderNav(); render();
}
const TABS = [["weighbridge", "weighment.create"], ["tickets", "weighment.read"], ["approvals", "weighment.approve"], ["billing", "billing.read"], ["payments", "billing.read"], ["stock", "stock.read"], ["fuel", "fuel.read"], ["maintenance", "maintenance.read"], ["payroll", "payroll.read"], ["compliance", "compliance.read"], ["excel", "excel.manage"], ["owner", "report.view"], ["masters", "master.read"], ["users", "user.manage"], ["reports", "report.view"], ["alerts", "report.view"]];
function renderNav() { if (!TABS.some(([k, p]) => k === tab && can(p))) { tab = (TABS.find(([, p]) => can(p)) || [])[0]; } $("#nav").innerHTML = TABS.filter(([, p]) => can(p)).map(([k]) => `<button class="btn ${k === tab ? "on" : ""}" data-k="${k}">${esc(t(k))}</button>`).join(""); document.querySelectorAll("#nav button").forEach(b => b.onclick = () => { tab = b.dataset.k; renderNav(); render(); }); }
async function loadMasters() { for (const k of ["vehicles", "customers", "drivers", "materials", "destinations", "stockyards", "equipment"]) cache[k] = await api("/" + k + "?status=active&limit=1000").catch(() => []); }
const opts = (list, label = "name", blank = true) => (blank ? "<option value=''>-</option>" : "") + list.map(x => `<option value="${x.id}">${esc(typeof label === "function" ? label(x) : x[label])}</option>`).join("");
const matName = m => (lang === "ta" && m.name_ta) || m.name;
const fmtT = kg => kg == null ? "-" : (kg / 1000).toFixed(3);
const hm = s => s ? new Date(s + "Z").toLocaleString("en-IN", { hour12: false, day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "-";

function render() { clearInterval(liveTimer); ({ weighbridge: vWeigh, tickets: vTickets, approvals: vApprovals, billing: vBilling, payments: vPayments, stock: vStock, fuel: vFuel, maintenance: vMaint, payroll: vPayroll, compliance: vComp, excel: vExcel, owner: vOwner, masters: vMasters, users: vUsers, reports: vReports, alerts: vAlerts }[tab] || (() => { }))(); }

// ---------------------------------------------------------------- weighbridge
async function vWeigh() {
  $("#view").innerHTML = `<div class="grid"><div>
   <div class="card"><h2>${t("live_weight")}</h2><div class="live"><span id="kg">0</span> <small>kg</small></div>
     <div style="text-align:center;margin-top:8px"><span id="stab" class="pill motion">-</span> <span class="hint" id="mode"></span></div>
     <div id="sim" class="row hidden" style="margin-top:10px"><label><span>${t("set_weight")}</span><input id="simKg" type="number" value="0"></label>
       <div style="display:flex;gap:6px;align-items:end;margin-bottom:10px"><button class="btn" id="simSet">OK</button><button class="btn" id="simMotion">${t("unstable")}</button></div></div></div>
   <div class="card" id="scanCard"><h2>📷 ${t("scan_image")}</h2>
     <div class="row"><label><span>${t("scan_kind")}</span><select id="scKind"><option value="auto">${t("kind_auto")}</option><option value="vehicle">${t("kind_vehicle")}</option><option value="slip">${t("kind_slip")}</option><option value="indicator">${t("kind_indicator")}</option></select></label>
       <label><span>&nbsp;</span><input id="scFile" type="file" accept="image/*" capture="environment"></label></div>
     <button type="button" class="btn" id="scCam">${t("scan_camera")}</button>
     <div id="scOut" style="margin-top:10px"></div></div>
   <form class="card" id="wf"><h2>${t("start_ticket")} <span class="hint"><kbd>F2</kbd></span></h2>
     <label><span>${t("vehicle")} <kbd>F1</kbd></span><input id="veh" list="vl" autocomplete="off" required placeholder="TN72AB1234"><datalist id="vl">${cache.vehicles.map(v => `<option value="${v.number}">`).join("")}</datalist></label>
     <div class="row"><label><span>${t("first_stage")}</span><select id="stage"><option value="tare">${t("empty")}</option><option value="gross">${t("loaded")}</option></select></label>
       <label><span>${t("material")}</span><select id="mat">${opts(cache.materials, matName)}</select></label></div>
     <div class="row"><label><span>${t("customer")} <b id="credInfo" class="hint"></b></span><select id="cust">${opts(cache.customers)}</select></label>
       <label><span>${t("driver")}</span><select id="drv">${opts(cache.drivers)}</select></label></div>
     <label><span>${t("destination")}</span><select id="dst">${opts(cache.destinations)}</select></label>
     <label style="display:flex;gap:8px;align-items:center"><input id="stored" type="checkbox" style="width:24px;min-height:24px"> <span style="margin:0">${t("use_stored_tare")} <b id="tareInfo"></b></span></label>
     <label style="display:flex;gap:8px;align-items:center"><input id="man" type="checkbox" style="width:24px;min-height:24px"> <span style="margin:0">${t("manual_weight")}</span></label>
     <div id="manBox" class="hidden"><div class="row"><label><span>kg</span><input id="mKg" type="number"></label><label><span>${t("reason")}</span><input id="mWhy"></label></div>
       <div class="row"><label><span>${t("approver")}</span><input id="mUser" value="manager"></label><label><span>${t("pin")}</span><input id="mPin" type="password" inputmode="numeric"></label></div></div>
     <label style="display:flex;gap:8px;align-items:center"><input id="credOv" type="checkbox" style="width:24px;min-height:24px"> <span style="margin:0">${t("credit_override")}</span></label>
     <div id="credBox" class="hidden"><label><span>${t("reason")}</span><input id="cWhy"></label>
       <div class="row"><label><span>${t("approver")}</span><input id="cUser" value="manager"></label><label><span>${t("pin")}</span><input id="cPin" type="password" inputmode="numeric"></label></div></div>
     <button class="btn primary big">${t("start_ticket")}</button></form></div>
   <div><div class="card"><h2>${t("open_tickets")}</h2><div id="open"></div></div>
   <div class="card"><h2>${t("completed")}</h2><div id="done"></div></div></div></div>`;
  $("#scFile").onchange = e => { if (e.target.files[0]) scan(e.target.files[0]); e.target.value = ""; };
  $("#scCam").onclick = async () => { $("#scOut").textContent = t("scanning"); try { applyScan(await api("/vision/from-camera?cam=front", { method: "POST" })); } catch (x) { $("#scOut").textContent = ""; toast(x.message, true); } };
  $("#man").onchange = e => $("#manBox").classList.toggle("hidden", !e.target.checked);
  $("#credOv").onchange = e => $("#credBox").classList.toggle("hidden", !e.target.checked);
  $("#cust").onchange = async e => { const id = e.target.value; if (!id) { $("#credInfo").textContent = ""; return; } try { const c = await api(`/customers/${id}/credit`); $("#credInfo").textContent = c.type === "credit" ? `(Exp ${money(c.total_exposure)} / Lim ${money(c.credit_limit)})` : "(Cash)"; } catch { $("#credInfo").textContent = ""; } };
  $("#veh").oninput = () => { const v = cache.vehicles.find(x => x.number === $("#veh").value.replace(/[\s-]/g, "").toUpperCase()); const ok = v && v.default_tare_weight; $("#tareInfo").textContent = ok ? `(${v.default_tare_weight} kg)` : ""; $("#stored").disabled = !ok; if (!ok) $("#stored").checked = false; if (v && ok) $("#stage").value = $("#stored").checked ? "gross" : $("#stage").value; };
  $("#stored").onchange = e => { if (e.target.checked) $("#stage").value = "gross"; };
  $("#wf").onsubmit = async e => {
    e.preventDefault();
    const b = { vehicle_number: $("#veh").value, first_stage: $("#stage").value, material_id: $("#mat").value || null, customer_id: $("#cust").value || null, driver_id: $("#drv").value || null, destination_id: $("#dst").value || null, use_stored_tare: $("#stored").checked };
    if ($("#man").checked) b.manual = { weight: +$("#mKg").value, reason: $("#mWhy").value, approver_username: $("#mUser").value, manager_pin: $("#mPin").value };
    if ($("#credOv").checked) b.credit_override = { reason: $("#cWhy").value, approver_username: $("#cUser").value, manager_pin: $("#cPin").value };
    try { const w = await api("/weighments", { method: "POST", body: b }); toast(w.ticket_no + (w.status === "completed" ? " ✓ " + w.net_weight + " kg" : " ✓")); $("#wf").reset(); $("#mPin").value = ""; $("#cPin").value = ""; $("#credInfo").textContent = ""; if (w.status === "completed") lastDone = w; refreshTickets(); } catch (x) { toast(x.message, true); }
  };
  $("#simSet").onclick = () => api("/scale/simulator", { method: "POST", body: { weight: +$("#simKg").value, stable: true } }).catch(x => toast(x.message, true));
  $("#simMotion").onclick = () => api("/scale/simulator", { method: "POST", body: { weight: +$("#simKg").value, stable: false } }).catch(x => toast(x.message, true));
  const tick = async () => { try { const r = await api("/scale/reading"); $("#kg").textContent = r.weight.toLocaleString("en-IN"); $("#stab").textContent = r.stable ? t("stable") : t("unstable"); $("#stab").className = "pill " + (r.stable ? "stable" : "motion"); $("#mode").textContent = r.mode; $("#sim").classList.toggle("hidden", r.mode !== "simulator"); } catch (x) { $("#kg").textContent = "---"; $("#stab").textContent = x.message.slice(0, 40); } };
  tick(); liveTimer = setInterval(tick, 700); refreshTickets();
}
async function refreshTickets() {
  const today = new Date().toISOString().slice(0, 10);
  const rows = await api(`/weighments?date_from=${today}&limit=60`).catch(() => []);
  openTickets = rows.filter(r => r.status === "open"); const done = rows.filter(r => r.status === "completed").slice(0, 8);
  if (!lastDone && done.length) lastDone = done[0];
  if (!$("#open")) return;
  $("#open").innerHTML = openTickets.length ? `<table>${openTickets.map(r => `<tr><td><b>${esc(r.vehicle_no)}</b><br><span class="hint">${esc(r.ticket_no)}</span></td><td>${esc(r.material)}<br><span class="hint">${esc(r.customer)}</span></td><td class="n">${r.first_stage === "tare" ? r.tare_weight : r.gross_weight} kg<br><span class="hint">${t(r.first_stage)}</span></td><td><button class="btn ok sm" data-w2="${r.id}">${t("second_weight")} <kbd>F4</kbd></button></td></tr>`).join("")}</table>` : `<span class="hint">${t("nothing")}</span>`;
  $("#done").innerHTML = done.length ? `<table>${done.map(r => `<tr><td><b>${esc(r.vehicle_no)}</b><br><span class="hint">${esc(r.ticket_no)}</span></td><td class="n"><b>${r.net_weight}</b> kg<br><span class="hint">${fmtT(r.net_weight)} t ${r.weight_source === "manual" ? "⚠" : ""}</span></td><td><button class="btn sm" data-pr="${r.id}">${t("print")} <kbd>F9</kbd></button></td></tr>`).join("")}</table>` : `<span class="hint">${t("nothing")}</span>`;
  document.querySelectorAll("[data-w2]").forEach(b => b.onclick = () => second(b.dataset.w2));
  document.querySelectorAll("[data-pr]").forEach(b => b.onclick = () => printTicket(b.dataset.pr));
}
async function second(id) {
  let body = {};
  if ($("#man") && $("#man").checked) body.manual = { weight: +$("#mKg").value, reason: $("#mWhy").value, approver_username: $("#mUser").value, manager_pin: $("#mPin").value };
  if ($("#credOv") && $("#credOv").checked) body.credit_override = { reason: $("#cWhy").value, approver_username: $("#cUser").value, manager_pin: $("#cPin").value };
  try { const w = await api(`/weighments/${id}/second-weight`, { method: "POST", body }); lastDone = w; toast(`${w.ticket_no}: ${w.net_weight} kg (${fmtT(w.net_weight)} t)`); refreshTickets(); if (can("weighment.print")) printTicket(w.id); } catch (x) { toast(x.message, true); }
}
async function printTicket(id) {
  const reprint = async why => api(`/weighments/${id}/print`, { method: "POST", body: { reprint_reason: why } });
  let r; try { r = await reprint(null); } catch (x) { if (!/reason/i.test(x.message)) return toast(x.message, true); const why = prompt(t("reason") + "?"); if (!why) return; try { r = await reprint(why); } catch (y) { return toast(y.message, true); } }
  const f = document.createElement("iframe"); f.style.cssText = "position:fixed;width:0;height:0;border:0"; document.body.appendChild(f);
  f.contentDocument.open(); f.contentDocument.write(r.format === "html" ? r.content : `<pre style="font:12px monospace">${esc(r.content)}</pre>`); f.contentDocument.close();
  setTimeout(() => { f.contentWindow.focus(); f.contentWindow.print(); setTimeout(() => f.remove(), 3000); }, 300);
}
document.addEventListener("keydown", e => {
  if (tab !== "weighbridge" || !token) return;
  if (e.key === "F1") { e.preventDefault(); $("#veh")?.focus(); }
  if (e.key === "F2") { e.preventDefault(); $("#wf")?.requestSubmit(); }
  if (e.key === "F4") { e.preventDefault(); if (openTickets[0]) second(openTickets[0].id); }
  if (e.key === "F9") { e.preventDefault(); if (lastDone) printTicket(lastDone.id); }
});

// ---------------------------------------------------------------- tickets
async function vTickets() {
  const today = new Date().toISOString().slice(0, 10);
  $("#view").innerHTML = `<div class="card"><div class="row" style="grid-template-columns:repeat(4,1fr)"><label><span>${t("date")}</span><input type="date" id="d1" value="${today}"></label><label><span>${t("date")}</span><input type="date" id="d2" value="${today}"></label><label><span>${t("vehicle")}</span><input id="fv"></label><label><span>${t("status")}</span><select id="fs"><option value="">-</option><option value="open">${t("open")}</option><option value="completed">${t("completed")}</option><option value="cancelled">${t("cancelled")}</option></select></label></div><button class="btn primary" id="go">${t("search")}</button></div><div class="card" id="tl"></div>`;
  const go = async () => {
    const q = new URLSearchParams({ date_from: $("#d1").value, date_to: $("#d2").value, limit: 300 }); if ($("#fv").value) q.set("vehicle", $("#fv").value); if ($("#fs").value) q.set("status", $("#fs").value);
    const rows = await api("/weighments?" + q).catch(x => (toast(x.message, true), []));
    $("#tl").innerHTML = `<table><tr><th>${t("ticket_no")}</th><th>${t("vehicle")}</th><th>${t("customer")}</th><th>${t("material")}</th><th class="n">${t("gross")}</th><th class="n">${t("tare")}</th><th class="n">${t("net")}</th><th>${t("status")}</th><th></th></tr>` + rows.map(r => `<tr><td>${esc(r.ticket_no)}<br><span class="hint">${hm(r.created_at)}</span></td><td>${esc(r.vehicle_no)}</td><td>${esc(r.customer)}</td><td>${esc(r.material)}</td><td class="n">${r.gross_weight ?? "-"}</td><td class="n">${r.tare_weight ?? "-"}</td><td class="n"><b>${r.net_weight ?? "-"}</b></td><td><span class="pill ${r.status}">${t(r.status)}</span> ${r.weight_source === "manual" ? "⚠" : ""}</td><td>${r.status === "completed" && can("weighment.print") ? `<button class="btn sm" data-p="${r.id}">${t("print")}</button> ` : ""}${r.status !== "cancelled" && can("weighment.request_correction") ? `<button class="btn sm" data-c="${r.id}">${t("correction")}</button> ` : ""}${r.status !== "cancelled" && can("weighment.approve") ? `<button class="btn sm danger" data-x="${r.id}">${t("cancel")}</button>` : ""}</td></tr>`).join("") + "</table>";
    document.querySelectorAll("[data-p]").forEach(b => b.onclick = () => printTicket(b.dataset.p));
    document.querySelectorAll("[data-c]").forEach(b => b.onclick = async () => { const why = prompt(t("reason") + " (min 5)"); if (!why) return; const cancel = confirm("OK = " + t("cancel") + "\nCancel = " + t("correction")); let ch = null; if (!cancel) { const f = prompt("customer_id / material_id / driver_id / destination_id / remarks  →  e.g. remarks=Plant 2"); if (!f) return; const [k, ...v] = f.split("="); ch = { [k.trim()]: v.join("=").trim() }; } try { await api(`/weighments/${b.dataset.c}/corrections`, { method: "POST", body: { request_type: cancel ? "cancel" : "correction", reason: why, proposed_changes: ch } }); toast("OK"); } catch (x) { toast(x.message, true); } });
    document.querySelectorAll("[data-x]").forEach(b => b.onclick = async () => { const why = prompt(t("reason") + " (min 5)"); if (!why) return; try { await api(`/weighments/${b.dataset.x}/cancel`, { method: "POST", body: { reason: why } }); go(); } catch (x) { toast(x.message, true); } });
  };
  $("#go").onclick = go; go();
}

// ---------------------------------------------------------------- approvals
async function vApprovals() {
  const rows = await api("/corrections?status=pending").catch(() => []);
  $("#view").innerHTML = `<div class="card"><h2>${t("approvals")}</h2>` + (rows.length ? `<table><tr><th>${t("ticket_no")}</th><th>Type</th><th>${t("reason")}</th><th>${t("requested_by")}</th><th></th></tr>` + rows.map(r => `<tr><td>${esc(r.ticket_no)}</td><td>${esc(r.request_type)}<br><span class="hint">${esc(JSON.stringify(r.proposed_changes || {}))}</span></td><td>${esc(r.reason)}</td><td>${esc(r.requested_by_name)}</td><td><button class="btn ok sm" data-a="${r.id}">${t("approve")}</button> <button class="btn danger sm" data-r="${r.id}">${t("reject")}</button></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`) + "</div>";
  const act = (k, a) => document.querySelectorAll(`[data-${k}]`).forEach(b => b.onclick = async () => { try { await api(`/corrections/${b.dataset[k]}/${a}`, { method: "POST", body: { note: prompt(t("reason")) || null } }); vApprovals(); } catch (x) { toast(x.message, true); } });
  act("a", "approve"); act("r", "reject");
}

// ---------------------------------------------------------------- masters
const MASTERS = {
  vehicles: [["number", "number", "text"], ["type", "type", "text"], ["owner_name", "owner", "text"], ["capacity_kg", "kg", "number"], ["default_tare_weight", "tare", "number"]],
  customers: [["name", "name", "text"], ["phone", "phone", "text"], ["gstin", "GSTIN", "text"], ["type", "type", "select:cash,credit"], ["credit_limit", "credit ₹", "number"]],
  drivers: [["name", "name", "text"], ["phone", "phone", "text"], ["licence_no", "licence", "text"]],
  materials: [["code", "code", "text"], ["name", "name", "text"], ["name_ta", "தமிழ்", "text"], ["hsn_code", "HSN", "text"], ["tax_rate", "GST %", "number"]],
  destinations: [["name", "name", "text"]],
};
let mk = "vehicles";
async function vMasters() {
  const rows = await api(`/${mk}?limit=500`).catch(() => []); const cols = MASTERS[mk];
  const w = can("master.write") || (can("master.quick_add") && ["vehicles", "drivers"].includes(mk));
  $("#view").innerHTML = `<div class="card"><div style="display:flex;gap:6px;flex-wrap:wrap">${Object.keys(MASTERS).map(k => `<button class="btn ${k === mk ? "primary" : ""}" data-m="${k}">${t(k.replace(/s$/, "")) }</button>`).join("")}</div></div>
   ${w ? `<form class="card" id="mf"><div class="row" style="grid-template-columns:repeat(${Math.min(cols.length, 5)},1fr)">${cols.map(([k, l, ty]) => `<label><span>${esc(l)}</span>${ty.startsWith("select") ? `<select name="${k}">${ty.slice(7).split(",").map(o => `<option>${o}</option>`).join("")}</select>` : `<input name="${k}" type="${ty}" ${["name", "number", "code"].includes(k) ? "required" : ""}>`}</label>`).join("")}</div><button class="btn primary">${t("add")}</button></form>` : ""}
   <div class="card"><table><tr>${cols.map(c => `<th>${esc(c[1])}</th>`).join("")}<th>${t("status")}</th></tr>${rows.map(r => `<tr>${cols.map(c => `<td>${esc(r[c[0]])}</td>`).join("")}<td>${esc(r.status)}</td></tr>`).join("")}</table></div>`;
  document.querySelectorAll("[data-m]").forEach(b => b.onclick = () => { mk = b.dataset.m; vMasters(); });
  if (w) $("#mf").onsubmit = async e => { e.preventDefault(); const o = {}; for (const [k, v] of new FormData(e.target)) { if (v === "") continue; const ty = cols.find(c => c[0] === k)[2]; o[k] = ty === "number" ? +v : v; } try { await api("/" + mk, { method: "POST", body: o }); await loadMasters(); vMasters(); } catch (x) { toast(x.message, true); } };
}

// ---------------------------------------------------------------- reports / alerts
async function vReports() {
  const today = new Date().toISOString().slice(0, 10);
  $("#view").innerHTML = `<div class="card"><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end"><label style="margin:0"><span>${t("date")}</span><input type="date" id="rd" value="${today}"></label><button class="btn primary" id="rg">${t("search")}</button><button class="btn" id="rx">Excel</button><button class="btn" id="rp">PDF</button></div></div><div id="rep"></div>`;
  const load = async () => {
    const r = await api("/reports/daily-dispatch?on=" + $("#rd").value); const tb = (rows, h) => `<table><tr><th>${h}</th><th class="n">${t("trips")}</th><th class="n">${t("tonnes")}</th></tr>${rows.map(x => `<tr><td>${esc(x.name)}</td><td class="n">${x.trips}</td><td class="n">${x.tonnes.toFixed(3)}</td></tr>`).join("")}</table>`;
    $("#rep").innerHTML = `<div class="card"><div class="kpi"><div><span class="hint">${t("trips")}</span><b>${r.totals.trips}</b></div><div><span class="hint">${t("tonnes")}</span><b>${r.totals.tonnes.toFixed(3)}</b></div><div><span class="hint">${t("open")}</span><b>${r.totals.open}</b></div><div><span class="hint">${t("cancelled")}</span><b>${r.totals.cancelled}</b></div><div><span class="hint">${t("manual_weight")}</span><b>${r.totals.manual_weights}</b></div></div></div>
     <div class="grid"><div class="card">${tb(r.by_material, t("material"))}</div><div class="card">${tb(r.by_customer, t("customer"))}</div></div><div class="card">${tb(r.by_vehicle, t("vehicle"))}</div>`;
  };
  const dl = async f => { try { const b = await api(`/reports/daily-dispatch?on=${$("#rd").value}&format=${f}`, { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `dispatch-${$("#rd").value}.${f}`; a.click(); } catch (x) { toast(x.message, true); } };
  $("#rg").onclick = load; $("#rx").onclick = () => dl("xlsx"); $("#rp").onclick = () => dl("pdf"); load();
}
async function vAlerts() {
  const today = new Date().toISOString().slice(0, 10);
  const rows = await api(`/reports/alerts?date_from=${today}&date_to=${today}`).catch(() => []);
  $("#view").innerHTML = `<div class="card"><h2>${t("alerts")}</h2>` + (rows.length ? `<table>${rows.map(a => `<tr><td class="sev-${a.severity}">${esc(a.type)}</td><td>${esc(a.ticket_no || "")}</td><td>${esc(a.vehicle || "")}</td><td>${esc(a.message)}</td></tr>`).join("")}</table>` : `<span class="hint">${t("nothing")}</span>`) + "</div>";
}

// ---------------------------------------------------------------- Phase 2: Owner Dashboard (ERP Home)
async function vOwner() {
  const today = new Date().toISOString().slice(0, 10);
  const [d, tks] = await Promise.all([
    api("/dashboard/owner").catch(x => (toast(x.message, true), null)),
    api(`/weighments?date_from=${today}&limit=30`).catch(() => []),
  ]);
  if (!d) return;
  const openCnt = tks.filter(x => x.status === "open").length;
  $("#view").innerHTML = `
    <div class="card" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div><h2 style="margin:0">Welcome, ${esc(me.full_name)} — ${esc(d.site)}</h2><span class="hint">${esc(d.date)}</span></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${can("weighment.create") ? `<button class="btn primary sm" onclick="tab='weighbridge';renderNav();render()">+ Weighment</button>` : ""}
        ${can("billing.write") ? `<button class="btn ok sm" onclick="tab='billing';renderNav();render()">+ Sales Invoice</button>` : ""}
        ${can("billing.write") ? `<button class="btn sm" onclick="tab='payments';renderNav();render()">+ Receipt</button>` : ""}
        <a class="btn sm" href="/owner" target="_blank">${t("mobile_app")} ↗</a>
      </div>
    </div>
    <div class="kpi-cards">
      <div class="kcard blue" onclick="tab='weighbridge';renderNav();render()"><span>Loading / Open</span><b>${openCnt}</b></div>
      <div class="kcard amber" onclick="tab='tickets';renderNav();render()"><span>${t("trips")} / ${t("tonnes")}</span><b>${d.dispatch.trips} (${d.dispatch.tonnes.toFixed(1)} t)</b></div>
      <div class="kcard green" onclick="tab='billing';renderNav();render()"><span>${t("billed_today")}</span><b>${money(d.billing.billed_today)}</b></div>
      <div class="kcard red" onclick="tab='payments';renderNav();render()"><span>${t("outstanding")}</span><b>${money(d.receivables.total_outstanding)}</b></div>
    </div>
    <div class="card"><h2>Sales & Dispatch Summary (${esc(d.date)})</h2>
      ${tks.length ? `<table><tr><th>Ref #</th><th>Time</th><th>Vehicle</th><th>Customer</th><th>Product</th><th class="n">Tonnes</th><th class="n">Est. ₹</th><th>Status</th></tr>` + tks.map(r => `<tr>
        <td><b>${esc(r.ticket_no)}</b></td><td>${hm(r.created_at)}</td><td>${esc(r.vehicle_no)}</td>
        <td>${esc(r.customer)}</td><td>${esc(r.material)}</td>
        <td class="n"><b>${fmtT(r.net_weight)}</b></td><td class="n">${r.estimated_amount ? money(r.estimated_amount) : "-"}</td>
        <td><span class="pill ${r.status}">${esc(r.status)}</span></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>
    <div class="grid">
      <div class="card"><h2>${t("material")}</h2>${d.dispatch.by_material.length ? `<table><tr><th>${t("material")}</th><th class="n">${t("trips")}</th><th class="n">${t("tonnes")}</th><th class="n">${t("amount")}</th></tr>` + d.dispatch.by_material.map(m => `<tr><td>${esc(m.material)}</td><td class="n">${m.trips}</td><td class="n">${m.tonnes.toFixed(3)}</td><td class="n">${money(m.amount)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}</div>
      <div class="card"><h2>Top Debtors</h2>${d.receivables.top_debtors.length ? `<table><tr><th>${t("customer")}</th><th class="n">${t("outstanding")}</th><th class="n">${t("overdue")}</th></tr>` + d.receivables.top_debtors.map(c => `<tr><td>${esc(c.customer_name)}</td><td class="n">${money(c.outstanding)}</td><td class="n">${money(c.overdue)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}</div>
    </div>`;
}

// ---------------------------------------------------------------- Phase 2: Billing
async function vBilling() {
  const [invs, tickets] = await Promise.all([
    api("/invoices?limit=100").catch(() => []),
    api("/weighments?status=completed&limit=200").catch(() => []),
  ]);
  const unbilled = tickets.filter(w => !w.invoice_id && w.material_id && w.net_weight > 0);
  $("#view").innerHTML = `
    ${can("billing.write") ? `<div class="card"><h2>${t("generate_invoice")}</h2>
      <div class="row"><label><span>${t("customer")}</span><select id="bCust">${opts(cache.customers)}</select></label>
      <label><span>Remarks</span><input id="bRem" placeholder="Optional"></label></div>
      <div id="bUnb" style="max-height:220px;overflow:auto;margin-bottom:10px"></div>
      <button class="btn primary" id="bGen">${t("generate_invoice")}</button></div>` : ""}
    <div class="card"><h2>${t("invoices")}</h2>
      ${invs.length ? `<table><tr><th>${t("invoice_no")}</th><th>${t("date")}</th><th>${t("customer")}</th><th class="n">${t("grand_total")}</th><th class="n">${t("paid")}</th><th class="n">${t("balance")}</th><th>${t("status")}</th><th></th></tr>` + invs.map(i => `<tr>
        <td><b>${esc(i.invoice_no)}</b><br><span class="hint">${i.irn ? "IRN ✓" : ""} ${i.eway_bill_no ? "EWB:" + esc(i.eway_bill_no) : ""}</span></td>
        <td>${esc(i.invoice_date)}</td><td>${esc(i.customer_name)}</td>
        <td class="n">${money(i.grand_total)}</td><td class="n">${money(i.paid_amount)}</td><td class="n"><b>${money(i.balance_amount)}</b></td>
        <td><span class="pill ${i.status}">${esc(i.status)}</span></td>
        <td>
          <button class="btn sm" data-ip="${i.id}">${t("print")}</button>
          <button class="btn sm" data-ipdf="${i.id}">PDF</button>
          ${i.status !== "cancelled" && can("billing.write") ? `<button class="btn sm" data-ewb="${i.id}">${t("eway_bill")}</button> <button class="btn sm" data-irn="${i.id}">${t("einvoice")}</button>` : ""}
          ${i.status !== "cancelled" && can("notify.send") ? `<button class="btn sm" data-wa="${i.id}">${t("send_whatsapp")}</button>` : ""}
          ${i.status !== "cancelled" && can("billing.approve") ? `<button class="btn sm danger" data-ic="${i.id}">${t("cancel")}</button>` : ""}
        </td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;

  if (can("billing.write")) {
    const drawUnb = () => {
      const cid = $("#bCust").value;
      const list = cid ? unbilled.filter(w => !w.customer_id || w.customer_id === cid) : unbilled;
      $("#bUnb").innerHTML = list.length ? `<table><tr><th></th><th>${t("ticket_no")}</th><th>${t("vehicle")}</th><th>${t("customer")}</th><th>${t("material")}</th><th class="n">${t("tonnes")}</th></tr>` + list.map(w => `<tr><td><input type="checkbox" class="utk" value="${w.id}" style="width:20px;min-height:20px"></td><td>${esc(w.ticket_no)}</td><td>${esc(w.vehicle_no)}</td><td>${esc(w.customer)}</td><td>${esc(w.material)}</td><td class="n">${fmtT(w.net_weight)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`;
    };
    $("#bCust").onchange = drawUnb; drawUnb();
    $("#bGen").onclick = async () => {
      const cid = $("#bCust").value; const wids = [...document.querySelectorAll(".utk:checked")].map(x => x.value);
      if (!cid || !wids.length) return toast("Select customer and at least 1 ticket", true);
      try { const inv = await api("/invoices", { method: "POST", body: { customer_id: cid, weighment_ids: wids, remarks: $("#bRem").value || null } }); toast(inv.invoice_no + " ✓"); vBilling(); }
      catch (x) { toast(x.message, true); }
    };
  }
  document.querySelectorAll("[data-ip]").forEach(b => b.onclick = async () => {
    const h = await api(`/invoices/${b.dataset.ip}/print?format=html`, { text: true });
    const w = window.open("", "_blank"); w.document.write(h); w.document.close();
  });
  document.querySelectorAll("[data-ipdf]").forEach(b => b.onclick = async () => {
    const bl = await api(`/invoices/${b.dataset.ipdf}/print?format=pdf`, { blob: true });
    const a = document.createElement("a"); a.href = URL.createObjectURL(bl); a.download = "invoice.pdf"; a.click();
  });
  document.querySelectorAll("[data-ewb]").forEach(b => b.onclick = async () => {
    const no = prompt("e-Way Bill No (min 6 chars):"); if (!no) return;
    try { await api(`/invoices/${b.dataset.ewb}/eway-bill`, { method: "POST", body: { eway_bill_no: no } }); toast("e-Way Bill saved"); vBilling(); } catch (x) { toast(x.message, true); }
  });
  document.querySelectorAll("[data-irn]").forEach(b => b.onclick = async () => {
    try { const r = await api(`/invoices/${b.dataset.irn}/einvoice`, { method: "POST" }); toast("IRN: " + r.irn.slice(0, 12) + "..."); vBilling(); } catch (x) { toast(x.message, true); }
  });
  document.querySelectorAll("[data-wa]").forEach(b => b.onclick = async () => {
    try { await api("/notifications/send", { method: "POST", body: { channel: "whatsapp", entity_type: "invoice", entity_id: b.dataset.wa } }); toast("WhatsApp sent ✓"); } catch (x) { toast(x.message, true); }
  });
  document.querySelectorAll("[data-ic]").forEach(b => b.onclick = async () => {
    const why = prompt(t("reason") + " (min 5)"); if (!why) return;
    try { await api(`/invoices/${b.dataset.ic}/cancel`, { method: "POST", body: { reason: why } }); toast("Cancelled"); vBilling(); } catch (x) { toast(x.message, true); }
  });
}

// ---------------------------------------------------------------- Phase 2: Payments & Ledger
async function vPayments() {
  const [pays, out] = await Promise.all([
    api("/payments?limit=100").catch(() => []),
    api("/reports/outstanding").catch(() => ({ totals: { outstanding: 0, overdue: 0, unbilled: 0 }, customers: [] })),
  ]);
  $("#view").innerHTML = `<div class="grid">
    ${can("billing.write") ? `<form class="card" id="pf"><h2>${t("record_payment")}</h2>
      <label><span>${t("customer")}</span><select name="customer_id" required>${opts(cache.customers)}</select></label>
      <div class="row"><label><span>${t("amount")} (₹)</span><input name="amount" type="number" step="0.01" required></label>
      <label><span>${t("mode")}</span><select name="mode"><option value="cash">Cash</option><option value="upi">UPI</option><option value="bank">Bank / NEFT</option><option value="cheque">Cheque</option></select></label></div>
      <label><span>${t("reference")}</span><input name="reference" placeholder="UPI / UTR / Cheque No"></label>
      <button class="btn primary">${t("record_payment")}</button></form>` : ""}
    <div class="card"><h2>${t("outstanding")}</h2>
      <div class="kpi" style="margin-bottom:10px">
        <div><span class="hint">${t("outstanding")}</span><b>${money(out.totals.outstanding)}</b></div>
        <div><span class="hint">${t("overdue")}</span><b style="color:var(--bad)">${money(out.totals.overdue)}</b></div>
        <div><span class="hint">${t("unbilled_tickets")}</span><b>${money(out.totals.unbilled)}</b></div>
      </div>
      <div style="display:flex;gap:6px;margin-bottom:8px">
        <button class="btn sm" id="outXls">Excel</button><button class="btn sm" id="outPdf">PDF</button>
      </div>
      ${out.customers.length ? `<table><tr><th>${t("customer")}</th><th class="n">${t("outstanding")}</th><th class="n">${t("overdue")}</th><th></th></tr>` + out.customers.map(c => `<tr><td>${esc(c.customer_name)}</td><td class="n"><b>${money(c.outstanding)}</b></td><td class="n">${money(c.overdue)}</td><td><button class="btn sm" data-ldg="${c.customer_id}">${t("ledger")}</button></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div></div>
    <div id="ldgBox" class="card hidden"></div>
    <div class="card"><h2>${t("payments")}</h2>
      ${pays.length ? `<table><tr><th>${t("receipt_no")}</th><th>${t("date")}</th><th>${t("customer")}</th><th>${t("mode")}</th><th class="n">${t("amount")}</th><th>${t("status")}</th><th></th></tr>` + pays.map(p => `<tr>
        <td><b>${esc(p.receipt_no)}</b></td><td>${esc(p.payment_date)}</td><td>${esc(p.customer_name)}</td><td>${esc(p.mode.toUpperCase())} ${esc(p.reference || "")}</td>
        <td class="n"><b>${money(p.amount)}</b></td><td><span class="pill ${p.status}">${esc(p.status)}</span></td>
        <td><button class="btn sm" data-rp="${p.id}">${t("print")}</button> ${p.status !== "cancelled" && can("billing.approve") ? `<button class="btn sm danger" data-rc="${p.id}">${t("cancel")}</button>` : ""}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;

  if (can("billing.write")) $("#pf").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); f.amount = +f.amount; f.auto_allocate = true;
    try { const r = await api("/payments", { method: "POST", body: f }); toast(r.receipt_no + " ✓"); vPayments(); } catch (x) { toast(x.message, true); }
  };
  $("#outXls").onclick = async () => { const b = await api("/reports/outstanding?format=xlsx", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "outstanding.xlsx"; a.click(); };
  $("#outPdf").onclick = async () => { const b = await api("/reports/outstanding?format=pdf", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "outstanding.pdf"; a.click(); };
  document.querySelectorAll("[data-ldg]").forEach(b => b.onclick = async () => {
    const l = await api(`/customers/${b.dataset.ldg}/ledger`);
    $("#ldgBox").classList.remove("hidden");
    $("#ldgBox").innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><h2>${esc(l.customer.name)} — ${t("ledger")}</h2>
      <div><button class="btn sm" id="lXls">Excel</button> <button class="btn sm" id="lPdf">PDF</button></div></div>
      <p class="hint">Closing: <b>${money(l.closing_balance)}</b> | Unbilled: <b>${money(l.exposure.unbilled_amount)}</b></p>
      <table><tr><th>${t("date")}</th><th>Ref</th><th>Description</th><th class="n">Debit</th><th class="n">Credit</th><th class="n">${t("balance")}</th></tr>` +
      l.entries.map(e => `<tr><td>${e.date}</td><td>${esc(e.ref_no)}</td><td>${esc(e.description)}</td><td class="n">${e.debit ? money(e.debit) : ""}</td><td class="n">${e.credit ? money(e.credit) : ""}</td><td class="n"><b>${money(e.balance)}</b></td></tr>`).join("") + "</table>";
    $("#lXls").onclick = async () => { const bl = await api(`/reports/customer-ledger?customer_id=${b.dataset.ldg}&format=xlsx`, { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(bl); a.download = "ledger.xlsx"; a.click(); };
    $("#lPdf").onclick = async () => { const bl = await api(`/reports/customer-ledger?customer_id=${b.dataset.ldg}&format=pdf`, { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(bl); a.download = "ledger.pdf"; a.click(); };
  });
  document.querySelectorAll("[data-rp]").forEach(b => b.onclick = async () => {
    const h = await api(`/payments/${b.dataset.rp}/print`, { text: true });
    const w = window.open("", "_blank"); w.document.write(h); w.document.close();
  });
  document.querySelectorAll("[data-rc]").forEach(b => b.onclick = async () => {
    const why = prompt(t("reason") + " (min 5)"); if (!why) return;
    try { await api(`/payments/${b.dataset.rc}/cancel`, { method: "POST", body: { reason: why } }); toast("Cancelled"); vPayments(); } catch (x) { toast(x.message, true); }
  });
}

// ---------------------------------------------------------------- Phase 2: Excel Integration
async function vExcel() {
  const st = await api("/excel/status");
  $("#view").innerHTML = `<div class="grid">
    <div class="card"><h2>${t("excel")}</h2>
      <p><b>Workbook Path:</b> <code>${esc(st.path)}</code></p>
      <p><b>Last Synced:</b> ${esc(st.last_synced_at || "-")} &nbsp; <b>Size:</b> ${st.size_bytes} bytes</p>
      ${st.locked_by_excel ? `<p class="sev-high">File is currently open in Excel — saved pending copy.</p>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn primary" id="xSync">${t("sync_excel")}</button>
        <button class="btn ok" id="xDl">${t("download_excel")}</button>
      </div>
    </div>
    <div class="card"><h2>${t("import_excel")}</h2>
      <div class="row"><label><span>${t("type")}</span><select id="xKind"><option value="customers">Customers</option><option value="vehicles">Vehicles</option><option value="rates">Rates</option><option value="payments">Payments</option></select></label>
      <div style="display:flex;align-items:end;margin-bottom:10px"><button class="btn" id="xTpl">${t("template")}</button></div></div>
      <label><span>Excel (.xlsx)</span><input type="file" id="xFile" accept=".xlsx"></label>
      <button class="btn primary" id="xUp">${t("upload")}</button>
      <pre id="xRes" class="hint"></pre>
    </div></div>`;
  $("#xSync").onclick = async () => { await api("/excel/sync", { method: "POST" }); toast("Excel workbook synced ✓"); vExcel(); };
  $("#xDl").onclick = async () => { const b = await api("/excel/workbook", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "quarry_ledger.xlsx"; a.click(); };
  $("#xTpl").onclick = async () => { const k = $("#xKind").value; const b = await api(`/excel/template/${k}`, { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `template-${k}.xlsx`; a.click(); };
  $("#xUp").onclick = async () => {
    const f = $("#xFile").files[0]; if (!f) return toast("Choose an .xlsx file", true);
    const fd = new FormData(); fd.append("file", f);
    try { const r = await api(`/excel/import/${$("#xKind").value}`, { method: "POST", form: fd }); $("#xRes").textContent = JSON.stringify(r, null, 2); toast(`Imported ${r.imported}, Updated ${r.updated}`); await loadMasters(); }
    catch (x) { toast(x.message, true); }
  };
}

// ---------------------------------------------------------------- Phase 3: Stock & Production
async function vStock() {
  const [sum, prods, rec, adjs] = await Promise.all([
    api("/stock/summary").catch(() => []),
    api("/production?limit=30").catch(() => []),
    api("/stock/reconciliation").catch(() => ({ materials: [] })),
    api("/stock/adjustments?status=pending").catch(() => []),
  ]);
  $("#view").innerHTML = `<div class="grid">
    ${can("stock.write") ? `<form class="card" id="prodF"><h2>${t("production")}</h2>
      <div class="row"><label><span>${t("stockyard")}</span><select name="stockyard_id" required>${opts(cache.stockyards, "name", false)}</select></label>
      <label><span>Shift</span><select name="shift"><option value="day">Day</option><option value="night">Night</option></select></label></div>
      <div class="row"><label><span>${t("raw_fed")}</span><input name="raw_material_fed_tonnes" type="number" step="0.001" required></label>
      <label><span>${t("run_hours")}</span><input name="crusher_run_hours" type="number" step="0.1" value="8"></label></div>
      <div class="row"><label><span>${t("material")}</span><select id="pMat">${opts(cache.materials, matName, false)}</select></label>
      <label><span>Output (t)</span><input id="pQty" type="number" step="0.001" required></label></div>
      <button class="btn primary">${t("save")}</button></form>` : ""}
    <div class="card"><h2>${t("stock")}</h2>
      ${sum.length ? `<table><tr><th>${t("material")}</th><th>${t("stockyard")}</th><th class="n">${t("tonnes")}</th></tr>` + sum.map(r => `<tr><td>${esc(r.material_code)} — ${esc(r.material_name)}</td><td>${esc(r.stockyard_name)}</td><td class="n"><b>${r.balance_tonnes.toFixed(3)}</b></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div></div>
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2>${t("reconciliation")}</h2>
      <button class="btn sm" id="recXls">Excel</button></div>
      ${rec.materials.length ? `<table><tr><th>${t("material")}</th><th class="n">Opening</th><th class="n">Prod</th><th class="n">Dispatch</th><th class="n">Adj</th><th class="n">Closing</th></tr>` + rec.materials.map(r => `<tr><td>${esc(r.material_code)}</td><td class="n">${r.opening.toFixed(3)}</td><td class="n">${r.production.toFixed(3)}</td><td class="n">${r.dispatch.toFixed(3)}</td><td class="n">${r.adjustment.toFixed(3)}</td><td class="n"><b>${r.closing.toFixed(3)}</b></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>
    ${adjs.length && can("stock.approve") ? `<div class="card"><h2>Pending Stock Adjustments</h2><table>` + adjs.map(a => `<tr><td>${esc(a.material_name)} (${esc(a.stockyard_name)})</td><td class="n">${a.qty_diff_tonnes} t</td><td>${esc(a.reason)}</td><td><button class="btn ok sm" data-saa="${a.id}">${t("approve")}</button> <button class="btn danger sm" data-sar="${a.id}">${t("reject")}</button></td></tr>`).join("") + `</table></div>` : ""}
    <div class="card"><h2>Recent ${t("production")}</h2>
      ${prods.length ? `<table><tr><th>${t("date")}</th><th>Shift</th><th class="n">${t("raw_fed")}</th><th class="n">Output (t)</th><th class="n">${t("yield")}</th><th>${t("status")}</th></tr>` + prods.map(p => `<tr><td>${esc(p.prod_date)}</td><td>${esc(p.shift)}</td><td class="n">${p.raw_material_fed_tonnes}</td><td class="n"><b>${p.total_output_tonnes}</b></td><td class="n">${p.yield_pct}%</td><td><span class="pill ${p.status}">${esc(p.status)}</span></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;

  if (can("stock.write") && $("#prodF")) $("#prodF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    const body = { stockyard_id: f.stockyard_id, shift: f.shift, raw_material_fed_tonnes: +f.raw_material_fed_tonnes, crusher_run_hours: +f.crusher_run_hours, outputs: [{ material_id: $("#pMat").value, qty_tonnes: +$("#pQty").value }] };
    try { await api("/production", { method: "POST", body }); toast("Production saved ✓"); vStock(); } catch (x) { toast(x.message, true); }
  };
  $("#recXls").onclick = async () => { const b = await api("/stock/reconciliation?format=xlsx", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "stock-reconciliation.xlsx"; a.click(); };
  document.querySelectorAll("[data-saa]").forEach(b => b.onclick = async () => { try { await api(`/stock/adjustments/${b.dataset.saa}/approve`, { method: "POST", body: {} }); vStock(); } catch (x) { toast(x.message, true); } });
  document.querySelectorAll("[data-sar]").forEach(b => b.onclick = async () => { try { await api(`/stock/adjustments/${b.dataset.sar}/reject`, { method: "POST", body: {} }); vStock(); } catch (x) { toast(x.message, true); } });
}

// ---------------------------------------------------------------- Phase 3: Fuel
async function vFuel() {
  const [tanks, issues, eff] = await Promise.all([
    api("/fuel/tanks").catch(() => []),
    api("/fuel/issues?limit=40").catch(() => []),
    api("/fuel/efficiency").catch(() => ({ vehicles: [], equipment: [] })),
  ]);
  $("#view").innerHTML = `
    <div class="card"><h2>${t("fuel_tanks")}</h2><div class="kpi">
      ${tanks.map(tk => `<div><span class="hint">${esc(tk.name)} (${esc(tk.fuel_type)})</span><b style="color:${tk.is_low ? "var(--bad)" : "inherit"}">${tk.current_stock_litres} / ${tk.capacity_litres} L</b></div>`).join("") || `<span class="hint">${t("nothing")}</span>`}
    </div></div>
    <div class="grid">
      ${can("fuel.write") ? `<form class="card" id="fiF"><h2>${t("fuel_issue")}</h2>
        <label><span>Tank</span><select name="tank_id" required>${opts(tanks, "name", false)}</select></label>
        <div class="row"><label><span>${t("vehicle")}</span><select name="vehicle_id">${opts(cache.vehicles, "number")}</select></label>
        <label><span>${t("equipment")}</span><select name="equipment_id">${opts(cache.equipment, "name")}</select></label></div>
        <div class="row"><label><span>${t("litres")}</span><input name="litres" type="number" step="0.01" required></label>
        <label><span>${t("meter")}</span><input name="meter_reading" type="number" step="0.1"></label></div>
        <button class="btn primary">${t("fuel_issue")}</button></form>` : ""}
      ${can("fuel.write") ? `<form class="card" id="fpF"><h2>${t("fuel_purchase")}</h2>
        <label><span>Tank</span><select name="tank_id" required>${opts(tanks, "name", false)}</select></label>
        <div class="row"><label><span>${t("litres")}</span><input name="litres" type="number" step="0.01" required></label>
        <label><span>Rate (₹/L)</span><input name="rate_per_litre" type="number" step="0.01" required></label></div>
        <label><span>Supplier</span><input name="supplier_name"></label>
        <button class="btn ok">${t("fuel_purchase")}</button></form>` : ""}
    </div>
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2>Recent ${t("fuel_issue")}</h2>
      <button class="btn sm" id="fEffXls">Efficiency Excel</button></div>
      ${issues.length ? `<table><tr><th>${t("date")}</th><th>Asset</th><th class="n">${t("litres")}</th><th class="n">${t("meter")}</th><th>Efficiency</th><th>Flag</th></tr>` + issues.map(i => `<tr><td>${esc(i.issue_date)}</td><td>${esc(i.vehicle_no || i.equipment_name)}</td><td class="n"><b>${i.litres}</b></td><td class="n">${i.meter_reading ?? "-"}</td><td>${i.efficiency_value ? i.efficiency_value + " " + i.efficiency_unit : "-"}</td><td>${i.is_abnormal ? `<span class="sev-high">⚠ ${esc(i.abnormal_reason || "Abnormal")}</span>` : "OK"}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;

  if (can("fuel.write") && $("#fiF")) $("#fiF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    const body = { tank_id: f.tank_id, vehicle_id: f.vehicle_id || null, equipment_id: f.equipment_id || null, litres: +f.litres, meter_reading: f.meter_reading ? +f.meter_reading : null };
    try { const r = await api("/fuel/issues", { method: "POST", body }); toast(r.is_abnormal ? "⚠ Issued (Abnormal flagged)" : "Fuel issued ✓", r.is_abnormal); vFuel(); } catch (x) { toast(x.message, true); }
  };
  if (can("fuel.write") && $("#fpF")) $("#fpF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    try { await api("/fuel/purchases", { method: "POST", body: { tank_id: f.tank_id, litres: +f.litres, rate_per_litre: +f.rate_per_litre, supplier_name: f.supplier_name || null } }); toast("Fuel purchase saved ✓"); vFuel(); } catch (x) { toast(x.message, true); }
  };
  $("#fEffXls").onclick = async () => { const b = await api("/fuel/efficiency?format=xlsx", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "fuel-efficiency.xlsx"; a.click(); };
}

// ---------------------------------------------------------------- Phase 4: Maintenance & Spares
async function vMaint() {
  const [tks, sps, schs] = await Promise.all([
    api("/maintenance/tickets").catch(() => []),
    api("/spares").catch(() => []),
    api("/maintenance/schedules").catch(() => []),
  ]);
  $("#view").innerHTML = `<div class="grid">
    ${can("maintenance.write") ? `<form class="card" id="mtF"><h2>Breakdown / Maintenance</h2>
      <div class="row"><label><span>${t("equipment")}</span><select name="equipment_id" required>${opts(cache.equipment, "name", false)}</select></label>
      <label><span>Type</span><select name="issue_type"><option value="breakdown">Breakdown</option><option value="scheduled">Scheduled</option></select></label></div>
      <label><span>Description</span><input name="description" required></label>
      <div class="row"><label><span>Downtime (hrs)</span><input name="downtime_hours" type="number" step="0.5" value="0"></label>
      <label><span>Labour ₹</span><input name="labour_cost" type="number" step="1" value="0"></label></div>
      <button class="btn primary">${t("add")}</button></form>` : ""}
    <div class="card"><h2>Spare Parts</h2>
      ${sps.length ? `<table><tr><th>Code</th><th>Name</th><th class="n">Stock</th><th class="n">Cost ₹</th></tr>` + sps.map(s => `<tr><td>${esc(s.code)}</td><td>${esc(s.name)}</td><td class="n" style="color:${s.is_low ? "var(--bad)" : "inherit"}"><b>${s.current_stock} ${esc(s.unit)}</b></td><td class="n">${money(s.unit_cost)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div></div>
    <div class="card"><h2>Maintenance Tickets</h2>
      ${tks.length ? `<table><tr><th>${t("date")}</th><th>${t("equipment")}</th><th>Description</th><th class="n">Total ₹</th><th>${t("status")}</th></tr>` + tks.map(r => `<tr><td>${esc(r.issue_date)}</td><td>${esc(r.equipment_name)}</td><td>${esc(r.description)}</td><td class="n">${money(r.total_cost)}</td><td><span class="pill ${r.status}">${esc(r.status)}</span></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;
  if (can("maintenance.write") && $("#mtF")) $("#mtF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); f.downtime_hours = +f.downtime_hours; f.labour_cost = +f.labour_cost;
    try { await api("/maintenance/tickets", { method: "POST", body: f }); toast("Ticket created ✓"); vMaint(); } catch (x) { toast(x.message, true); }
  };
}

// ---------------------------------------------------------------- Phase 4: Payroll, Expenses & Profit/Tonne
async function vPayroll() {
  const [emps, cats, prof] = await Promise.all([
    api("/employees").catch(() => []),
    api("/expense-categories").catch(() => []),
    api("/reports/profit").catch(() => null),
  ]);
  $("#view").innerHTML = `
    ${prof ? `<div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2>${t("profit_per_tonne")} (${prof.date_from} to ${prof.date_to})</h2>
      <button class="btn sm" id="profXls">Excel</button></div>
      <div class="kpi"><div><span class="hint">Tonnes</span><b>${prof.tonnes_dispatched.toFixed(1)} t</b></div>
      <div><span class="hint">Revenue</span><b>${money(prof.revenue)}</b></div>
      <div><span class="hint">Total Cost</span><b>${money(prof.costs.total)}</b></div>
      <div><span class="hint">Net Profit</span><b>${money(prof.net_profit)}</b></div>
      <div><span class="hint">${t("profit_per_tonne")}</span><b>${money(prof.profit_per_tonne)}</b></div></div></div>` : ""}
    <div class="grid">
      ${can("accounts.write") ? `<form class="card" id="expF"><h2>Record Expense</h2>
        <div class="row"><label><span>Category</span><select name="category_id" required>${opts(cats, "name", false)}</select></label>
        <label><span>${t("amount")} ₹</span><input name="amount" type="number" step="0.01" required></label></div>
        <div class="row"><label><span>Vendor</span><input name="vendor_name"></label>
        <label><span>${t("mode")}</span><select name="payment_mode"><option value="cash">Cash</option><option value="upi">UPI</option><option value="bank">Bank</option></select></label></div>
        <button class="btn primary">${t("save")}</button></form>` : ""}
      <div class="card"><h2>Employees</h2>
        ${emps.length ? `<table><tr><th>Code</th><th>Name</th><th>Role</th><th>Wage</th></tr>` + emps.map(e => `<tr><td>${esc(e.code)}</td><td>${esc(e.name)}</td><td>${esc(e.role_title)}</td><td>${money(e.wage_rate)} / ${esc(e.wage_type)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
      </div></div>`;
  if ($("#profXls")) $("#profXls").onclick = async () => { const b = await api("/reports/profit?format=xlsx", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "profit-per-tonne.xlsx"; a.click(); };
  if (can("accounts.write") && $("#expF")) $("#expF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); f.amount = +f.amount;
    try { await api("/expenses", { method: "POST", body: f }); toast("Expense saved ✓"); vPayroll(); } catch (x) { toast(x.message, true); }
  };
}

// ---------------------------------------------------------------- Phase 5: Compliance & Tally
async function vComp() {
  const [permsList, lics, blasts] = await Promise.all([
    api("/permits").catch(() => []),
    api("/licences").catch(() => []),
    api("/blasting").catch(() => []),
  ]);
  $("#view").innerHTML = `
    <div class="card" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <h2 style="margin:0">${t("compliance")}</h2>
      <button class="btn primary" id="tallyBtn">Export Tally XML</button>
    </div>
    <div class="grid">
      <div class="card"><h2>Permits</h2>
        ${permsList.length ? `<table><tr><th>Permit No</th><th>Valid To</th><th class="n">Remaining (t)</th><th>${t("status")}</th></tr>` + permsList.map(p => `<tr><td>${esc(p.permit_no)}</td><td>${esc(p.valid_to)}</td><td class="n"><b>${p.remaining_tonnes}</b></td><td><span class="pill ${p.status}">${esc(p.status)}</span></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
      </div>
      <div class="card"><h2>Leases & Licences</h2>
        ${lics.length ? `<table><tr><th>Type</th><th>No</th><th>Expiry</th><th>Days</th></tr>` + lics.map(l => `<tr><td>${esc(l.licence_type)}</td><td>${esc(l.licence_no)}</td><td>${esc(l.expiry_date)}</td><td style="color:${l.expiring_soon ? "var(--bad)" : "inherit"}"><b>${l.days_to_expiry} d</b></td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
      </div>
    </div>
    <div class="card"><h2>Blast Logs (${blasts.length})</h2>
      ${blasts.length ? `<table><tr><th>${t("date")}</th><th>Holes</th><th>Explosive</th><th class="n">Qty (kg)</th><th>Blaster</th></tr>` + blasts.map(b => `<tr><td>${esc(b.blast_date)}</td><td>${b.holes_count}</td><td>${esc(b.explosive_type)}</td><td class="n">${b.qty_kg}</td><td>${esc(b.blaster_name)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>`;
  $("#tallyBtn").onclick = async () => { const b = await api("/exports/tally", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "tally-vouchers.xml"; a.click(); };
}

// ---------------------------------------------------------------- Users & Passwords (Owner)
async function vUsers() {
  const list = await api("/users").catch(() => []);
  $("#view").innerHTML = `<div class="grid">
    <form class="card" id="uF"><h2>Create Employee / User</h2>
      <div class="row"><label><span>Username</span><input name="username" minlength="3" required></label>
      <label><span>Full Name</span><input name="full_name" required></label></div>
      <div class="row"><label><span>Password (min 8)</span><input name="password" type="password" minlength="8" required></label>
      <label><span>Manager PIN (4-8 digits, optional)</span><input name="pin" pattern="\\d{4,8}" inputmode="numeric"></label></div>
      <div class="row"><label><span>Role</span><select name="role"><option value="operator">Weighbridge Operator</option><option value="manager">Manager</option><option value="accountant">Accountant</option><option value="supervisor">Supervisor</option><option value="store">Store/Fuel In-charge</option><option value="owner">Owner/Admin</option></select></label>
      <label><span>Language</span><select name="language"><option value="en">English</option><option value="ta">தமிழ்</option></select></label></div>
      <button class="btn primary">Create User</button></form>
    <div class="card"><h2>Staff Accounts</h2>
      <table><tr><th>Username</th><th>Name</th><th>Role</th><th>Active</th><th></th></tr>` +
      list.map(u => `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.full_name)}</td><td>${esc(u.roles.join(", "))}</td><td>${u.is_active ? "Yes" : "No"}</td>
        <td><button class="btn sm" data-upw="${u.id}">Reset Password</button></td></tr>`).join("") + `</table>
    </div></div>`;
  $("#uF").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); if (!f.pin) delete f.pin;
    try { await api("/users", { method: "POST", body: f }); toast("User created ✓"); vUsers(); } catch (x) { toast(x.message, true); }
  };
  document.querySelectorAll("[data-upw]").forEach(b => b.onclick = async () => {
    const pw = prompt("New password (min 8 chars):"); if (!pw || pw.length < 8) return;
    try { await api(`/users/${b.dataset.upw}`, { method: "PATCH", body: { password: pw } }); toast("Password updated ✓"); } catch (x) { toast(x.message, true); }
  });
}

loadLang(lang).then(show);

// ---------------------------------------------------------------- Free Tamil Voice & Chat AI Assistant
(() => {
  const btn = document.createElement("button");
  btn.className = "btn primary";
  btn.textContent = "🤖 தமிழ் AI";
  btn.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:60;border-radius:99px;box-shadow:0 4px 14px rgba(0,0,0,.25)";
  const box = document.createElement("div");
  box.className = "card hidden";
  box.style.cssText = "position:fixed;right:16px;bottom:72px;width:min(360px,92vw);z-index:60;box-shadow:0 8px 24px rgba(0,0,0,.28)";
  box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><b>🤖 தமிழ் AI உதவியாளர்</b><button class="btn sm" id="aiX">✕</button></div>
    <div id="aiLog" style="max-height:200px;overflow:auto;font-size:13px;margin-bottom:8px;padding:6px;background:var(--bg);border-radius:8px"></div>
    <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:8px">
      <button class="btn sm aiq">இன்றைய விற்பனை?</button><button class="btn sm aiq">பாக்கி தொகை?</button>
      <button class="btn sm aiq">ஸ்டாக் இருப்பு?</button><button class="btn sm aiq">டீசல்?</button>
      <button class="btn sm aiq">லாபம்?</button><button class="btn sm aiq">மாற்றங்கள் / Audit?</button>
      <button class="btn sm aiq">எச்சரிக்கைகள்?</button>
    </div>
    <div style="display:flex;gap:6px"><input id="aiIn" placeholder="தமிழில் கேளுங்கள்..."><button class="btn sm" id="aiMic" title="Speak Tamil">🎤</button><button class="btn primary sm" id="aiGo">➤</button></div>`;
  document.body.append(btn, box);
  btn.onclick = () => box.classList.toggle("hidden");
  box.querySelector("#aiX").onclick = () => box.classList.add("hidden");

  const ask = async msg => {
    if (!msg.trim() || !token) return;
    const log = box.querySelector("#aiLog");
    log.innerHTML += `<div><b>You:</b> ${esc(msg)}</div>`;
    try {
      const r = await api("/ai/chat", { method: "POST", body: { message: msg, lang } });
      log.innerHTML += `<div style="color:var(--pri);margin-bottom:6px"><b>AI:</b> ${esc(r.reply)}</div>`;
      log.scrollTop = log.scrollHeight;
    } catch (e) { log.innerHTML += `<div class="err">${esc(e.message)}</div>`; }
  };
  box.querySelector("#aiGo").onclick = () => { const i = box.querySelector("#aiIn"); ask(i.value); i.value = ""; };
  box.querySelector("#aiIn").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); box.querySelector("#aiGo").click(); } };
  box.querySelectorAll(".aiq").forEach(b => b.onclick = () => ask(b.textContent));
  box.querySelector("#aiMic").onclick = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return toast("Voice input requires Chrome/Edge", true);
    const rec = new SR(); rec.lang = lang === "ta" ? "ta-IN" : "en-IN";
    rec.onresult = e => ask(e.results[0][0].transcript);
    rec.start();
  };
})();


// ---------------------------------------------------------------- image scan -> auto-fill
async function scan(file) {
  $("#scOut").textContent = t("scanning");
  const fd = new FormData(); fd.append("file", file, file.name || "scan.jpg"); fd.append("kind", $("#scKind").value);
  try { applyScan(await api("/vision/analyze", { method: "POST", form: fd })); } catch (x) { $("#scOut").textContent = ""; toast(x.message, true); }
}
function applyScan(r) {
  const f = r.fields || {}, m = r.matches || {}, chips = [], fire = (sel, ev) => $(sel).dispatchEvent(new Event(ev));
  const chip = (txt, ok) => `<span class="pill ${ok ? "completed" : "open"}" style="margin:2px">${esc(txt)}</span>`;
  const setSel = (sel, v) => { const o = $(sel); if (v && [...o.options].some(x => x.value === v.id)) { o.value = v.id; return true; } return false; };
  if (m.vehicle) {
    $("#veh").value = m.vehicle.number; fire("#veh", "input");
    chips.push(chip("🚚 " + m.vehicle.number + (m.vehicle.registered ? " ✓" : " — " + t("not_registered")), m.vehicle.registered));
    (m.vehicle.similar_registered || []).forEach(n => chips.push(`<button type="button" class="btn sm" data-use="${esc(n)}">${t("use_instead")}: ${esc(n)}</button>`));
    (f.alternatives || []).forEach(n => chips.push(`<button type="button" class="btn sm" data-use="${esc(n)}">${t("use_instead")}: ${esc(n)}</button>`));
    if (!m.vehicle.registered && can("master.quick_add")) chips.push(`<button type="button" class="btn sm primary" id="scReg">${t("register_vehicle")}</button>`);
  }
  for (const [k, sel, ic] of [["customer", "#cust", "👤"], ["material", "#mat", "🪨"], ["driver", "#drv", "🧑‍✈️"], ["destination", "#dst", "📍"]]) {
    const v = m[k]; if (!v) continue;
    if (v.id && setSel(sel, v)) { fire(sel, "change"); chips.push(chip(`${ic} ${v.name} (${Math.round(v.score * 100)}%)`, v.score >= 0.85)); }
    else chips.push(chip(`${ic} "${v.name}" — ${t("not_registered")}`, false));
  }
  if (f.weight_kg) {
    $("#man").checked = true; fire("#man", "change"); $("#mKg").value = f.weight_kg; $("#mWhy").value = "Read from indicator photo (scan " + r.scan_id.slice(0, 8) + ")";
    chips.push(chip(`⚖ ${f.weight_kg} kg — ${t("scan_weight")}`, false)); $("#mPin").focus();
  }
  const sw = ["gross_kg", "tare_kg", "net_kg"].filter(k => f[k]).map(k => `${k.replace("_kg", "")}: ${f[k]} kg`).join(" · ");
  const warn = (r.warnings || []).map(w => `<div class="hint" style="color:var(--warn)">⚠ ${esc(w)}</div>`).join("");
  $("#scOut").innerHTML = `<div>${chips.join(" ") || `<span class="hint">${t("nothing")}</span>`}</div>${sw ? `<div class="hint">${t("slip_says")}: ${esc(sw)}</div>` : ""}${warn}
    <div class="hint">${t("scan_provider")}: ${esc(r.provider)} · ${Math.round((r.confidence || 0) * 100)}% — ${t("scan_confirm")}</div>`;
  $("#scOut").querySelectorAll("[data-use]").forEach(b => b.onclick = () => { $("#veh").value = b.dataset.use; fire("#veh", "input"); });
  const reg = $("#scReg"); if (reg) reg.onclick = async () => { try { const v = await api("/vehicles", { method: "POST", body: { number: m.vehicle.number } }); cache.vehicles.push(v); $("#vl").insertAdjacentHTML("beforeend", `<option value="${esc(v.number)}">`); reg.remove(); toast(v.number + " ✓"); } catch (x) { toast(x.message, true); } };
}

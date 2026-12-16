"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let T = {}, lang = localStorage.lang || "en", token = localStorage.token || "", me = null, mTab = "today";
const t = k => T[k] || k;
const money = n => "₹ " + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function toast(msg, bad) { const e = $("#toast"); e.textContent = msg; e.className = "show" + (bad ? " bad" : ""); clearTimeout(toast.h); toast.h = setTimeout(() => e.className = "", 3200); }

async function api(path, { method = "GET", body, blob } = {}) {
  const r = await fetch("/api" + path, { method, headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(token ? { Authorization: "Bearer " + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 401 && token) { logout(); throw new Error("Session expired"); }
  if (!r.ok) { let d = r.statusText; try { const j = await r.json(); d = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { } throw new Error(d); }
  return blob ? r.blob() : r.json();
}
async function loadLang(l) { lang = l; localStorage.lang = l; T = await (await fetch("/api/i18n/" + l)).json(); $("#mLang").value = l; }
function logout() { token = ""; localStorage.removeItem("token"); boot(); }

$("#mLoginForm").onsubmit = async e => {
  e.preventDefault();
  try {
    const r = await api("/auth/login", { method: "POST", body: Object.fromEntries(new FormData(e.target)) });
    token = r.access_token; localStorage.token = token; await loadLang(r.user.language || lang); boot();
  } catch (x) { $("#mErr").textContent = x.message; }
};
$("#mOut").onclick = logout;
$("#mLang").onchange = async e => { await loadLang(e.target.value); render(); };

async function boot() {
  if (!token) { $("#mApp").classList.add("hidden"); $("#mLogin").classList.remove("hidden"); return; }
  try { const r = await api("/auth/me"); me = r.user; } catch { return; }
  $("#mLogin").classList.add("hidden"); $("#mApp").classList.remove("hidden");
  $("#mWho").textContent = me.full_name;
  render();
}

const MTABS = [["today", "owner"], ["receivables", "receivables"], ["approvals", "approvals"], ["alerts", "alerts"], ["excel", "excel"]];
async function render() {
  $("#mNav").innerHTML = MTABS.map(([k, lk]) => `<button class="${k === mTab ? "on" : ""}" data-t="${k}">${esc(t(lk))}</button>`).join("");
  document.querySelectorAll("#mNav button").forEach(b => b.onclick = () => { mTab = b.dataset.t; render(); });
  if (mTab === "today") return vToday();
  if (mTab === "receivables") return vRec();
  if (mTab === "approvals") return vApp();
  if (mTab === "alerts") return vAlerts();
  if (mTab === "excel") return vExcel();
}

async function vToday() {
  const d = await api("/dashboard/owner");
  $("#mSite").textContent = d.site;
  const maxT = Math.max(1, ...d.trend_7d.map(x => x.tonnes));
  $("#mView").innerHTML = `
    <div class="card"><div class="kpi">
      <div><span class="hint">${t("trips")}</span><b>${d.dispatch.trips}</b></div>
      <div><span class="hint">${t("tonnes")}</span><b>${d.dispatch.tonnes.toFixed(2)}</b></div>
      <div><span class="hint">${t("billed_today")}</span><b>${money(d.billing.billed_today)}</b></div>
      <div><span class="hint">${t("collected_today")}</span><b>${money(d.billing.collected_today)}</b></div>
      <div><span class="hint">${t("production")}</span><b>${d.production.produced_tonnes.toFixed(1)} t</b></div>
      <div><span class="hint">${t("fuel")}</span><b>${d.fuel.issued_today_litres.toFixed(0)} L</b></div>
    </div></div>
    <div class="card"><h2>${t("material")} (${d.date})</h2>
      ${d.dispatch.by_material.length ? `<table><tr><th>${t("material")}</th><th class="n">${t("trips")}</th><th class="n">${t("tonnes")}</th><th class="n">${t("amount")}</th></tr>` + d.dispatch.by_material.map(m => `<tr><td>${esc(m.material)}</td><td class="n">${m.trips}</td><td class="n">${m.tonnes.toFixed(3)}</td><td class="n">${money(m.amount)}</td></tr>`).join("") + "</table>" : `<span class="hint">${t("nothing")}</span>`}
    </div>
    <div class="card"><h2>7-Day Tonnes</h2>
      ${d.trend_7d.map(x => `<div class="bar-row"><span style="width:82px">${x.date.slice(5)}</span><div class="bar-fill" style="width:${Math.round((x.tonnes / maxT) * 55)}%"></div><b>${x.tonnes.toFixed(1)} t</b></div>`).join("")}
    </div>`;
}

async function vRec() {
  const d = await api("/dashboard/owner");
  $("#mView").innerHTML = `
    <div class="card"><div class="kpi">
      <div><span class="hint">${t("outstanding")}</span><b>${money(d.receivables.total_outstanding)}</b></div>
      <div><span class="hint">${t("overdue")}</span><b style="color:var(--bad)">${money(d.receivables.total_overdue)}</b></div>
      <div><span class="hint">${t("unbilled_tickets")}</span><b>${money(d.receivables.unbilled_dispatch)}</b></div>
    </div></div>
    <div class="card"><h2>Top Debtors</h2>
      ${d.receivables.top_debtors.length ? `<table>${d.receivables.top_debtors.map(c => `<tr><td><b>${esc(c.customer_name)}</b><br><span class="hint">${t("overdue")}: ${money(c.overdue)}</span></td><td class="n"><b>${money(c.outstanding)}</b></td><td>${c.phone ? `<button class="btn sm" data-rem="${c.customer_id}">${t("send_whatsapp")}</button>` : ""}</td></tr>`).join("")}</table>` : `<span class="hint">${t("nothing")}</span>`}
    </div>`;
  document.querySelectorAll("[data-rem]").forEach(b => b.onclick = async () => {
    try { await api("/notifications/send", { method: "POST", body: { channel: "whatsapp", entity_type: "reminder", entity_id: b.dataset.rem } }); toast("Reminder sent"); }
    catch (x) { toast(x.message, true); }
  });
}

async function vApp() {
  const rows = await api("/corrections?status=pending").catch(() => []);
  $("#mView").innerHTML = `<div class="card"><h2>${t("approvals")}</h2>` + (rows.length ? rows.map(r => `<div style="border-bottom:1px solid var(--line);padding:8px 0"><b>${esc(r.ticket_no)}</b> (${esc(r.request_type)})<div class="hint">${esc(r.reason)} — ${esc(r.requested_by_name)}</div><div style="margin-top:6px"><button class="btn ok sm" data-a="${r.id}">${t("approve")}</button> <button class="btn danger sm" data-r="${r.id}">${t("reject")}</button></div></div>`).join("") : `<span class="hint">${t("nothing")}</span>`) + "</div>";
  const act = (k, a) => document.querySelectorAll(`[data-${k}]`).forEach(b => b.onclick = async () => { try { await api(`/corrections/${b.dataset[k]}/${a}`, { method: "POST", body: { note: "Mobile owner" } }); vApp(); } catch (x) { toast(x.message, true); } });
  act("a", "approve"); act("r", "reject");
}

async function vAlerts() {
  const today = new Date().toISOString().slice(0, 10);
  const rows = await api(`/reports/alerts?date_from=${today}&date_to=${today}`).catch(() => []);
  $("#mView").innerHTML = `<div class="card"><h2>${t("alerts")}</h2>` + (rows.length ? `<table>${rows.map(a => `<tr><td class="sev-${a.severity}">${esc(a.type)}</td><td>${esc(a.ticket_no || a.vehicle || "")}</td><td>${esc(a.message)}</td></tr>`).join("")}</table>` : `<span class="hint">${t("nothing")}</span>`) + "</div>";
}

async function vExcel() {
  const st = await api("/excel/status");
  $("#mView").innerHTML = `<div class="card"><h2>${t("excel")}</h2>
    <p class="hint">Last synced: ${esc(st.last_synced_at || "-")}</p>
    <p><button class="btn primary big" id="mDlXls">${t("download_excel")}</button></p>
    <p><button class="btn big" id="mSyncXls">${t("sync_excel")}</button></p>
  </div>`;
  $("#mSyncXls").onclick = async () => { await api("/excel/sync", { method: "POST" }); toast("Synced"); vExcel(); };
  $("#mDlXls").onclick = async () => { const b = await api("/excel/workbook", { blob: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "quarry_ledger.xlsx"; a.click(); };
}

loadLang(lang).then(boot);

"use strict";
{
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; };
const history = [];
let current = "chat";

async function api(path, body) {
  const opt = body === undefined ? { credentials: "same-origin" } :
    { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Jarvis-Request": "1" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = { error: "BAD_RESPONSE" }; }
  if (r.status === 401 && path !== "/api/login") { show(false); }
  return { status: r.status, data };
}

function show(authed) {
  $("login").hidden = authed; $("app").hidden = !authed; $("nav").hidden = !authed;
  $("conn").textContent = authed ? "collegato" : "non autenticato";
  $("conn").className = "pill " + (authed ? "ok" : "bad");
  if (authed) openTab(current);
}

async function boot() {
  const s = await api("/api/session");
  if (s.status !== 200) { $("conn").textContent = "offline"; $("conn").className = "pill bad"; return; }
  if (!s.data.password_configured) { $("loginMsg").textContent = "Password non ancora impostata sul PC: esegui la procedura di configurazione."; }
  show(s.data.authenticated);
}

$("loginForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("loginMsg").textContent = "";
  const r = await api("/api/login", { password: $("pw").value });
  $("pw").value = "";
  if (r.status === 200) show(true);
  else $("loginMsg").textContent = r.status === 429 ? "Troppi tentativi: riprova tra qualche minuto." : r.status === 503 ? "Password non impostata sul PC." : "Password errata.";
});

document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => openTab(b.dataset.tab)));
function openTab(t) {
  current = t;
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".tab").forEach((s) => { s.hidden = s.id !== "tab-" + t; });
  ({ stato: loadStato, missioni: loadMissioni, delega: loadDelega, agenti: loadAgenti, registro: loadRegistro, info: loadInfo }[t] || (() => {}))();
}

function addMsg(who, text, meta) {
  const m = el("div", "msg " + (who === "me" ? "me" : "j"), text);
  if (meta) m.appendChild(el("small", null, meta));
  $("chatLog").appendChild(m);
  m.scrollIntoView({ block: "end" });
  return m;
}

$("chatForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = $("chatText").value.trim();
  if (!text) return;
  $("chatText").value = "";
  addMsg("me", text);
  const wait = addMsg("j", "Jarvis sta pensando sul PC…");
  const btn = ev.submitter; if (btn) btn.disabled = true;
  const r = await api("/api/chat", { text, history: history.slice(-6) });
  if (btn) btn.disabled = false;
  wait.remove();
  if (r.data && r.data.ok) {
    addMsg("j", r.data.reply, "modello locale " + r.data.model + " · " + (r.data.seconds || "?") + " s");
    history.push({ role: "user", text }, { role: "jarvis", text: r.data.reply });
  } else {
    addMsg("j", "Risposta non disponibile: " + ((r.data && (r.data.explain || r.data.error)) || r.status));
  }
});

function kv(pairs) {
  const d = el("div", "kv");
  pairs.forEach(([k, v]) => { d.appendChild(el("b", null, k)); d.appendChild(el("span", null, v == null ? "—" : v)); });
  return d;
}
function card(title, child) { const c = el("div", "card"); c.appendChild(el("h3", null, title)); if (child) c.appendChild(child); return c; }

async function loadStato() {
  const box = $("stato"); box.textContent = "Lettura dal PC…";
  const r = await api("/api/status"); if (r.status !== 200) { box.textContent = "Errore " + r.status; return; }
  const p = r.data.pc, s = r.data.services; box.textContent = "";
  box.appendChild(card("PC " + p.host, kv([["CPU", p.cpu_pct + " %"], ["RAM libera", p.ram_free_h + " di " + p.ram_total_h], ["Disco libero", p.disk_free_h], ["Acceso da", p.uptime_h], ["Letto", p.at]])));
  box.appendChild(card("Servizi", kv([["Ollama", s.ollama.up ? "attivo" : "NON attivo"], ["Modelli residenti", (s.ollama.resident || []).join(", ") || "nessuno"],
    ["Modelli installati", (s.ollama.installed || []).join(", ")], ["Gateway desktop", s.gateway_desktop.up ? "attivo" : "NON attivo"],
    ["Ciclo", s.loop.running ? "in esecuzione " + (s.loop.current || "") : "fermo"], ["Segnale STOP", s.loop.stop_flag ? "presente" : "assente"],
    ["Confinamento", s.confinement.qualified ? "qualificato " + s.confinement.measured_at : "NON qualificato"]])));
  const cf = r.data.server.candidate_functions || [];
  box.appendChild(card("Codice scritto dagli agenti (candidato, non caricato dal server)", kv(cf.map((c) => [c.module, c.status + " · " + c.sha256]))));
  const n = await api("/api/notifications");
  if (n.status === 200) box.appendChild(card("Risultati delle missioni", kv((n.data.notifications || []).slice(0, 8).map((x) => [x.title, x.body + " · " + (x.at || "").slice(0, 16)]))));
}

// result notifications: poll every 60 s while the app is open; a banner announces results not seen yet on this phone
async function pollNotifications() {
  let seen = ""; try { seen = localStorage.getItem("jarvis_seen") || ""; } catch (e) { seen = ""; }
  const n = await api("/api/notifications" + (seen ? "?since=" + encodeURIComponent(seen) : ""));
  if (n.status !== 200) return;
  const fresh = n.data.notifications || [];
  if (fresh.length) {
    const b = el("div", "card", "Nuovi risultati: " + fresh.slice(0, 3).map((x) => x.title).join(" · "));
    b.addEventListener("click", () => b.remove()); document.body.prepend(b);
    try { localStorage.setItem("jarvis_seen", fresh[0].at); } catch (e) { /* storage unavailable */ }
  }
}
setInterval(() => { if (document.visibilityState === "visible") pollNotifications().catch(() => {}); }, 60000);

async function loadMissioni() {
  const box = $("missioni"); box.textContent = "…";
  const r = await api("/api/missions"); if (r.status !== 200) { box.textContent = "Errore " + r.status; return; }
  box.textContent = "";
  if (!r.data.missions.length) box.appendChild(el("p", "muted", "Nessuna missione."));
  r.data.missions.forEach((m) => {
    const c = el("div", "card");
    const h = el("h3", null, m.title); c.appendChild(h);
    const st = el("span", "st " + m.state, m.state + (m.proposal_state ? " · " + m.proposal_state : "")); c.appendChild(st);
    const bar = el("div", "bar"); const i = el("i"); i.style.width = (m.progress.percent || 0) + "%"; bar.appendChild(i); c.appendChild(bar);
    c.appendChild(kv([["ID", m.task_id], ["Avanzamento", m.progress.done + "/" + m.progress.total + " passi (" + m.progress.percent + "%)"],
      ["Tentativi", m.attempts], ["Revisioni", m.review_rounds], ["Riprese", m.resumes], ["Durata", m.duration],
      ["Esito", m.result ? (m.result.outcome + (m.result.reason ? " · " + m.result.reason : "") + (m.result.commit ? " · " + m.result.commit.slice(0, 8) : "")) : "—"]]));
    if (m.state === "WAITING_APPROVAL") {
      const row = el("div", "row");
      const a = el("button", null, "Approva"); a.addEventListener("click", async () => { const r = await api("/api/missions/" + m.task_id + "/approve", {}); if (r.status === 403 && r.data.note) alertLine(r.data.note); loadMissioni(); });
      const rj = el("button", "ghost", "Rifiuta"); rj.addEventListener("click", async () => { await api("/api/missions/" + m.task_id + "/reject", {}); loadMissioni(); });
      row.appendChild(a); row.appendChild(rj); c.appendChild(row);
    }
    const det = el("button", "ghost", "Dettagli"); det.addEventListener("click", () => missionDetail(m.task_id, c, det)); c.appendChild(det);
    box.appendChild(c);
  });
}
async function missionDetail(id, c, btn) {
  btn.disabled = true;
  const r = await api("/api/missions/" + id); if (r.status !== 200) return;
  (r.data.messages || []).forEach((m) => {
    c.appendChild(el("p", "muted", "#" + m.seq + " " + m.from + " → " + m.to + " · " + m.kind + " · " + m.at));
    c.appendChild(el("pre", null, typeof m.content === "string" ? m.content : JSON.stringify(m.content, null, 1)));
  });
}
$("btnLoop").addEventListener("click", async () => { const r = await api("/api/loop/start", { max: 1 }); alertLine(r.data.ok ? "Ciclo avviato (pid " + r.data.pid + ")." : "Non avviato: " + r.data.error); setTimeout(loadMissioni, 1500); });
function stopControlMessage(action, r) {
  const d = (r && r.data) || {};
  if (r && r.status === 200 && d.ok === true && d.acknowledged === true) {
    return d.note || (action === "stop" ? "STOP confermato." : "Ripresa confermata.");
  }
  if (action === "stop" && d.stop_requested === true) return "STOP richiesto, conferma non ricevuta. Verifica lo stato.";
  return (action === "stop" ? "STOP non confermato" : "Ripresa non confermata") + (d.error ? ": " + d.error : ". Verifica lo stato.");
}
async function requestStopControl(action) {
  try { alertLine(stopControlMessage(action, await api("/api/" + action, {}))); }
  catch (_) { alertLine(stopControlMessage(action, null)); }
}
$("btnStop").addEventListener("click", () => requestStopControl("stop"));
$("btnResume").addEventListener("click", () => requestStopControl("resume"));
$("goalForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = $("goalText").value.trim(); if (!text) return;
  const r = await api("/api/goals", { text }); $("goalText").value = "";
  alertLine(r.data.ok ? "Proposta " + r.data.task_id + " in attesa di approvazione." : "Errore: " + r.data.error); loadMissioni();
});
function alertLine(t) { const p = el("p", "muted", t); $("missioni").prepend(p); }

const DEPS = ["engineering", "trading", "chart", "research", "platform"];
function dlgMsg(r, ok) {
  const e = r.data && r.data.error;
  const txt = { REAUTH_REQUIRED: "Serve un accesso recente: esci e rientra.", OWNER_SESSION_REQUIRED: "Sessione non valida.",
    OBJECTIVES_INVALID: "Scrivi almeno un obiettivo.", DELEGATION_REVOKED: "Delega revocata.", DELEGATION_EXPIRED: "Delega scaduta.",
    LOOP_ALREADY_RUNNING: "Il ciclo è già in esecuzione.", STOP_PRESENT: "STOP attivo: premi Riprendi prima." }[e];
  alert(e ? (txt || e) : ok);
}
async function loadDelega() {
  const deps = $("dlgDeps");
  if (!deps.childElementCount) DEPS.forEach((d) => { const l = el("label", null, " " + d); const c = el("input"); c.type = "checkbox"; c.value = d; c.checked = d === "engineering"; l.prepend(c); deps.appendChild(l); });
  const r = await api("/api/delegations");
  const box = $("delega"); box.textContent = "";
  if (r.status !== 200) { box.appendChild(el("p", "note", "Deleghe non disponibili.")); return; }
  if (!r.data.delegations.length) box.appendChild(el("p", "note", "Nessuna delega. Jarvis non agisce in autonomia finché non ne autorizzi una."));
  r.data.delegations.slice().reverse().forEach((d) => {
    const c = el("div", "card");
    if (d.error) { c.appendChild(el("b", null, d.delegation_id + " — " + d.error)); box.appendChild(c); return; }
    c.appendChild(el("b", null, d.delegation_id + " · rev " + d.revision + " · " + (d.active ? "ATTIVA" : d.revoked ? "REVOCATA" : "SCADUTA")));
    c.appendChild(el("div", "note", "Identità: " + d.operator));
    c.appendChild(el("div", null, "Obiettivi: " + d.objectives.join(" · ")));
    c.appendChild(el("div", "note", "Reparti: " + d.departments.join(", ") + " · Strumenti: " + d.tools.join(", ")));
    c.appendChild(el("div", "note", "File: " + d.file_globs.join(", ") + " · Missioni: " + d.mission_patterns.join(", ")));
    c.appendChild(el("div", "note", "Risorse: RAM " + d.resources.max_ram_gb + " GB, " + d.resources.max_missions + " missioni, " + d.resources.max_inferences_per_mission + " inferenze/missione · Premium 0 €"));
    if (d.active) c.appendChild(el("div", "note", "Scade tra " + Math.round(d.seconds_left / 3600 * 10) / 10 + " h"));
    c.appendChild(el("div", "note", "Registro attività: " + (d.activity_chain_ok ? "integro" : "ALTERATO")));
    d.missions.forEach((m) => c.appendChild(el("div", "note", "• " + m.task_id + " — " + m.state + (m.result ? " (" + m.result + ")" : ""))));
    const row = el("div", "row");
    if (d.active) {
      const go = el("button", null, "Avvia missioni delegate");
      go.onclick = async () => { dlgMsg(await api("/api/delegations/" + d.delegation_id + "/start", {}), "Ciclo delegato avviato."); loadDelega(); };
      const ext = el("button", "ghost", "Proroga 8 h");
      ext.onclick = async () => { dlgMsg(await api("/api/delegations/" + d.delegation_id + "/modify", { hours: d.seconds_left / 3600 + 8 }), "Nuova revisione firmata."); loadDelega(); };
      const rv = el("button", "danger", "Revoca subito");
      rv.onclick = async () => { if (!confirm("Revocare la delega? Le missioni in corso si fermano al passo successivo.")) return; dlgMsg(await api("/api/delegations/" + d.delegation_id + "/revoke", {}), "Delega revocata."); loadDelega(); };
      row.append(go, ext, rv);
    }
    const act = el("button", "ghost", "Attività");
    act.onclick = async () => { const a = await api("/api/delegations/" + d.delegation_id + "/activity"); const pre = el("pre", null, (a.data.activity || []).map((x) => x.at.slice(11, 19) + " " + x.kind + " " + JSON.stringify(x.detail)).join("\n")); c.appendChild(pre); };
    row.appendChild(act);
    c.appendChild(row);
    box.appendChild(c);
  });
}
$("dlgForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const departments = [...document.querySelectorAll("#dlgDeps input:checked")].map((x) => x.value);
  const r = await api("/api/delegations", { objectives: $("dlgObj").value, departments, hours: Number($("dlgHours").value),
    resources: { max_missions: Number($("dlgMax").value) } });
  dlgMsg(r, "Delega autorizzata e firmata.");
  if (r.status === 200) $("dlgObj").value = "";
  loadDelega();
});

async function loadAgenti() {
  const box = $("agenti"); box.textContent = "…";
  const r = await api("/api/agents"); if (r.status !== 200) { box.textContent = "Errore " + r.status; return; }
  box.textContent = "";
  r.data.agents.forEach((a) => {
    const c = card(a.id + " · " + a.role, kv([["Modello", a.model || "deterministico"], ["Inferenze", a.inferences], ["Ultima attività", a.last_active_at]]));
    (a.last_messages || []).forEach((m) => c.appendChild(el("p", "muted", m.kind + " → " + m.to + " · " + m.mission + " · " + m.at + " · " + m.sha)));
    box.appendChild(c);
  });
  const ch = r.data.message_chain;
  box.appendChild(card("Registro messaggi", kv([["Integrità catena", ch.ok ? "verificata" : "ROTTA al #" + ch.broken_at], ["Messaggi", ch.count]])));
}

async function loadRegistro(ev) {
  if (ev) ev.preventDefault();
  const box = $("registro"); box.textContent = "…";
  const r = await api("/api/registry?q=" + encodeURIComponent($("regQ").value || "")); if (r.status !== 200) { box.textContent = "Errore " + r.status; return; }
  box.textContent = "";
  r.data.deltas.forEach((d) => {
    const c = card(d.title || d.name, kv([["File", d.name], ["Data", d.date], ["Maturità certificata", d.certified != null ? d.certified + "/100" : "—"]]));
    c.appendChild(el("p", "muted", d.summary));
    const b = el("button", "ghost", "Apri"); b.addEventListener("click", async () => { b.disabled = true; const t = await api("/api/registry/" + d.name); c.appendChild(el("pre", null, t.data.text || "")); });
    c.appendChild(b); box.appendChild(c);
  });
  if (r.data.knowledge.length) {
    const c = card("Knowledge e Failure Memory");
    r.data.knowledge.forEach((k) => c.appendChild(el("p", "muted", (k.source === "failure_memory" ? "✗ " : "✓ ") + (k.text || k.lesson) + " · " + k.mission_id)));
    box.appendChild(c);
  }
}
$("regForm").addEventListener("submit", loadRegistro);

async function loadInfo() {
  const box = $("info"); box.textContent = "…";
  const r = await api("/api/capabilities"); const s = await api("/api/sessions");
  box.textContent = "";
  const c = card("Cosa Jarvis può fare ora");
  (r.data.capabilities || []).forEach((k) => { const d = el("div", "cap"); d.appendChild(el("span", k.available ? "y" : "n", k.available ? "✓" : "✗")); d.appendChild(el("span", null, k.detail)); c.appendChild(d); });
  box.appendChild(c);
  box.appendChild(card("Sessioni attive", kv((s.data.sessions || []).map((x) => [x.id, x.addr + " · scade " + new Date(x.expires * 1000).toLocaleString("it-IT")]))));
}
$("btnRevoke").addEventListener("click", async () => { await api("/api/sessions/revoke_all", {}); show(false); });
$("btnLogout").addEventListener("click", async () => { await api("/api/logout", {}); show(false); });

boot();
}

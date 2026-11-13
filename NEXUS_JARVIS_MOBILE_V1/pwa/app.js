const BLOCKED = new Set(["BLOCKED", "ESCALATION_REQUIRED"]);
const TYPE_LABELS = {
  project_status: "Stato progetto",
  agent: "Agente",
  task: "Task",
  decision: "Decisione",
  notification: "Notifica",
  report: "Report",
  opportunity: "Opportunità",
};
const EVIDENCE_LABELS = {
  real: "verificata nel contratto",
  synthetic: "sintetica",
  partial: "parziale",
  unverified: "non verificata",
};
const SEEN_KEY = "jarvis-mobile-seen";

const state = { filter: "all", unread: false, waiting: false, priority: false, feed: null };

function band(card) {
  const verified = card.evidence_level === "real";
  if (verified && card.severity === "critical") return 0;
  if (verified && card.event_type === "decision" && card.requires_user_action) return 1;
  if (verified && BLOCKED.has(card.status)) return 2;
  if (card.verified_completion) return 3;
  if (card.severity === "critical") return 4;
  if (card.event_type === "decision" && card.requires_user_action) return 5;
  if (BLOCKED.has(card.status)) return 6;
  if (card.status === "COMPLETED") return 7;
  if (card.event_type === "opportunity") return 9;
  return 8;
}

function visibleCards(cards, options) {
  const seen = options.seen || new Set();
  return cards.filter((card) => {
    if (options.filter === "nexus" && !String(card.project_id).startsWith("NEXUS")) return false;
    if (options.filter === "jarvis" && !String(card.project_id).startsWith("JARVIS")) return false;
    if (options.filter === "agents" && card.event_type !== "agent") return false;
    if (options.filter === "tasks" && card.event_type !== "task") return false;
    if (options.filter === "decisions" && card.event_type !== "decision") return false;
    if (options.filter === "alerts" && card.severity !== "critical" && card.severity !== "high") return false;
    if (options.filter === "completed" && card.status !== "COMPLETED") return false;
    if (options.unread && seen.has(card.event_id)) return false;
    if (options.waiting && !card.requires_user_action) return false;
    if (options.priority && band(card) > 6) return false;
    return true;
  });
}

function readSeen() {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(SEEN_KEY) || "[]");
    return new Set(Array.isArray(parsed) ? parsed : []);
  } catch (error) {
    return new Set();
  }
}

function remember(eventId) {
  const seen = readSeen();
  seen.add(eventId);
  sessionStorage.setItem(SEEN_KEY, JSON.stringify([...seen]));
}

function rome(value) {
  if (!value) return "UNKNOWN";
  const moment = new Date(value);
  if (Number.isNaN(moment.getTime())) return "UNKNOWN";
  return new Intl.DateTimeFormat("it-IT", {
    timeZone: "Europe/Rome",
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(moment) + " Europe/Rome";
}

function countText(value, status) {
  if (value === null || value === undefined) {
    return status === "OFFLINE" ? "OFFLINE" : "UNKNOWN";
  }
  return String(value) + " verificate";
}

function tagClass(card) {
  if (card.severity === "critical" || card.display_status === "OFFLINE") return "critical";
  if (card.severity === "high" || card.display_status === "STALE" || card.display_status === "UNKNOWN") return "high";
  if (card.verified_completion) return "ok";
  return "";
}

function metric(label, value) {
  const block = document.createElement("article");
  block.className = "metric";
  const name = document.createElement("span");
  name.textContent = label;
  const strong = document.createElement("strong");
  strong.textContent = value;
  block.append(name, strong);
  return block;
}

function renderToday(feed) {
  const today = feed.today;
  const root = document.querySelector("#today");
  root.replaceChildren();
  const grid = document.createElement("div");
  grid.className = "metrics";
  grid.append(
    metric("Stato generale", today.nexus_status),
    metric("Ultimo aggiornamento verificato", today.last_verified_at ? rome(today.last_verified_at) : "UNKNOWN"),
    metric("Decisioni in attesa", countText(today.verified_pending_decisions, today.nexus_status)),
    metric("Task bloccate", countText(today.verified_blocked_tasks, today.nexus_status)),
    metric("Agenti attivi osservati", countText(today.observed_active_agents, today.nexus_status)),
    metric("Avvisi critici", countText(today.verified_critical, today.nexus_status)),
  );
  const note = document.createElement("p");
  note.className = "meta";
  note.textContent = "I conteggi usano solo righe fresche con evidenza verificata. Se una fonte manca, il numero resta assente.";
  const sources = document.createElement("div");
  sources.className = "sources";
  feed.sources.forEach((source) => {
    sources.append(metric(source.source_id, source.status));
  });
  root.append(grid, note, sources);
}

function cardArticle(card) {
  const article = document.createElement("article");
  article.className = "card";
  article.dataset.eventId = card.event_id;
  article.dataset.eventType = card.event_type;
  const title = document.createElement("h3");
  title.textContent = card.title;
  const summary = document.createElement("p");
  summary.textContent = card.summary;
  const tags = document.createElement("div");
  tags.className = "tags";
  [TYPE_LABELS[card.event_type] || card.event_type, card.display_status, card.project_id,
    EVIDENCE_LABELS[card.evidence_level] || "UNKNOWN", card.source_id].forEach((label) => {
    const tag = document.createElement("span");
    tag.className = "tag " + tagClass(card);
    tag.textContent = label;
    tags.append(tag);
  });
  const when = document.createElement("time");
  when.dateTime = card.occurred_at;
  when.textContent = rome(card.occurred_at);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "expander";
  button.textContent = "Dettagli";
  const detail = document.createElement("div");
  detail.className = "detail";
  detail.hidden = true;
  const limits = (card.limitations || []).join(" ");
  detail.textContent = "Prossima azione: " + card.next_action + " Limite: " + (limits || "nessuno")
    + " Riferimento: " + card.evidence_ref + " Fonti: " + (card.source_ids || [card.source_id]).join(", ");
  button.addEventListener("click", () => {
    detail.hidden = !detail.hidden;
    button.setAttribute("aria-expanded", String(!detail.hidden));
    remember(card.event_id);
    if (state.unread) renderFeed();
  });
  article.append(title, summary, tags, when, button, detail);
  if (card.requires_user_action) {
    const proposal = document.createElement("p");
    proposal.className = "meta";
    proposal.textContent = card.action_type === "proposal"
      ? "Proposta distinta da un'approvazione eseguibile."
      : "Richiede il proprietario, fuori da questo schermo.";
    const blocked = document.createElement("button");
    blocked.type = "button";
    blocked.className = "quiet";
    blocked.disabled = true;
    blocked.setAttribute("aria-disabled", "true");
    blocked.dataset.executable = "false";
    blocked.textContent = "Proposta non eseguibile";
    article.append(proposal, blocked);
  }
  if (card.agent_claim_only) {
    const claim = document.createElement("p");
    claim.className = "meta";
    claim.textContent = "Completamento dichiarato dall'agente, senza prova verificata.";
    article.append(claim);
  }
  return article;
}

function renderList(target, cards) {
  const root = document.querySelector(target);
  root.replaceChildren();
  if (!cards.length) {
    const empty = document.createElement("p");
    empty.className = "meta";
    empty.textContent = "Nessuna card con questo filtro.";
    root.append(empty);
    return;
  }
  cards.forEach((card) => root.append(cardArticle(card)));
}

function renderFeed() {
  const cards = visibleCards(state.feed.cards, {
    filter: state.filter,
    unread: state.unread,
    waiting: state.waiting,
    priority: state.priority,
    seen: readSeen(),
  });
  renderList("#feed", cards);
  document.querySelector("#result-count").textContent = cards.length + " aggiornamenti nel filtro";
}

function renderInbox(feed) {
  renderList("#inbox", visibleCards(feed.cards, { filter: "all", priority: true, seen: new Set() }));
}

function renderWidget(feed) {
  const widget = feed.widget;
  const root = document.querySelector("#widget");
  root.replaceChildren();
  const grid = document.createElement("div");
  grid.className = "metrics";
  grid.append(
    metric("Stato", widget.nexus_status),
    metric("Aggiornamento", widget.last_verified_at ? rome(widget.last_verified_at) : "UNKNOWN"),
    metric("Decisioni", countText(widget.verified_pending_decisions, widget.nexus_status)),
    metric("Task bloccate", countText(widget.verified_blocked_tasks, widget.nexus_status)),
    metric("Agenti osservati", countText(widget.observed_active_agents, widget.nexus_status)),
  );
  const list = document.createElement("div");
  list.className = "stack";
  (widget.highlights || []).forEach((item) => {
    const row = document.createElement("p");
    row.className = "card";
    row.textContent = item.title + " — " + item.display_status + " — " + (EVIDENCE_LABELS[item.evidence_level] || "UNKNOWN");
    list.append(row);
  });
  const links = document.createElement("p");
  links.className = "meta";
  links.textContent = "Feed: " + widget.feed_href + ". Conversazione: non collegata. " + widget.conversation_note;
  root.append(grid, list, links);
}

function showOffline() {
  document.querySelector("#today").textContent = "OFFLINE. La fixture non è stata letta. Nessun conteggio sostitutivo.";
  document.querySelector("#inbox").textContent = "OFFLINE";
  document.querySelector("#feed").textContent = "OFFLINE";
  document.querySelector("#widget").textContent = "OFFLINE";
}

function boot() {
  const voice = document.querySelector("#voice");
  voice.addEventListener("click", (event) => {
    event.preventDefault();
  });
  document.addEventListener("click", (event) => {
    const blocked = event.target.closest("[data-executable='false']");
    if (!blocked) return;
    event.preventDefault();
  });
  document.querySelectorAll("[data-filter]").forEach((button) => {
    button.addEventListener("click", () => {
      state.filter = button.dataset.filter;
      document.querySelectorAll("[data-filter]").forEach((item) => {
        item.setAttribute("aria-pressed", String(item === button));
      });
      renderFeed();
    });
  });
  ["unread", "waiting", "priority"].forEach((name) => {
    document.querySelector("#" + name).addEventListener("click", (event) => {
      state[name] = !state[name];
      event.currentTarget.setAttribute("aria-pressed", String(state[name]));
      renderFeed();
    });
  });
  fetch("./synthetic_feed.json").then((response) => {
    if (!response.ok) throw new Error("OFFLINE");
    return response.json();
  }).then((feed) => {
    if (!feed.synthetic || feed.live_services) throw new Error("OFFLINE");
    state.feed = feed;
    renderToday(feed);
    renderInbox(feed);
    renderFeed();
    renderWidget(feed);
    const note = document.querySelector("#voice-note");
    if (feed.voice && feed.voice.note) note.textContent = feed.voice.note
      + " Non c’è un microfono da attivare. La chat testuale è sul computer.";
  }).catch(showOffline);
  if (location.protocol.startsWith("http") && "serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }
}

if (typeof document !== "undefined") boot();

const api = { band, visibleCards };
if (typeof window !== "undefined") window.JarvisMobile = api;
if (typeof module !== "undefined" && module.exports) module.exports = api;

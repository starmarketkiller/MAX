// FINAL-FIX-01 — useDiscovery: caricamento, risposte obsolete al cambio di sessione, scritture serializzate, errori, persistenza dello stato di ricerca. Fixture sintetiche.
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn(), put: jest.fn() } }));

import api from "@/lib/api";
import useDiscovery, { pivotKindFromAnchor, formatSpan, WRITABLE } from "./useDiscovery";
import { eventCard, defer, flush } from "@/test/multichart.fixtures";

let out; let root; let host;
function H({ sid }) { out.current = useDiscovery(sid); return null; }
const render = (sid) => act(async () => { root.render(<H sid={sid} />); });

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  out = { current: null };
  host = document.createElement("div");
  root = createRoot(host);
  api.get.mockReset(); api.post.mockReset(); api.put.mockReset();
});
afterEach(async () => { await act(async () => root.unmount()); });

const route = (map) => api.get.mockImplementation(async (url) => {
  for (const [k, v] of Object.entries(map)) if (url.includes(k)) return typeof v === "function" ? v(url) : v;
  throw new Error("unexpected " + url);
});

test("carica schede e stato della ricerca della sessione; loaded solo dopo la risposta", async () => {
  const d = defer();
  route({ "/sessions/SA/events": () => d.promise, "/sessions/SA/research": { data: { research: { dataset_id: "SYN-A" } } } });
  await render("SA");
  expect(out.current.loaded).toBe(false);
  expect(out.current.events).toEqual([]);
  d.resolve({ data: { events: [eventCard()] } });
  await flush(act);
  expect(out.current.loaded).toBe(true);
  expect(out.current.events.map((e) => e.event_id)).toEqual(["E1"]);
  expect(out.current.research.dataset_id).toBe("SYN-A");
});

test("senza sessione non fa richieste", async () => {
  await render(null);
  expect(api.get).not.toHaveBeenCalled();
  expect(out.current.loaded).toBe(false);
});

test("RISPOSTA OBSOLETA: una risposta lenta della sessione A non sovrascrive la sessione B", async () => {
  const dA = defer();
  route({
    "/sessions/SA/events": () => dA.promise, "/sessions/SA/research": { data: { research: { dataset_id: "DA" } } },
    "/sessions/SB/events": { data: { events: [eventCard({ event_id: "EB", name: "di B" })] } }, "/sessions/SB/research": { data: { research: { dataset_id: "DB" } } },
  });
  await render("SA");
  await render("SB");
  await flush(act);
  expect(out.current.events.map((e) => e.event_id)).toEqual(["EB"]);
  dA.resolve({ data: { events: [eventCard({ event_id: "EA", name: "di A" })] } });       // arriva DOPO: deve essere scartata
  await flush(act);
  expect(out.current.events.map((e) => e.event_id)).toEqual(["EB"]);
  expect(out.current.research.dataset_id).toBe("DB");
  expect(out.current.loaded).toBe(true);
});

test("cambio di sessione svuota subito lo stato precedente (nessuna scheda altrui visibile durante il caricamento)", async () => {
  const dB = defer();
  route({
    "/sessions/SA/events": { data: { events: [eventCard({ event_id: "EA" })] } }, "/sessions/SA/research": { data: { research: null } },
    "/sessions/SB/events": () => dB.promise, "/sessions/SB/research": { data: { research: null } },
  });
  await render("SA"); await flush(act);
  expect(out.current.events).toHaveLength(1);
  await render("SB");
  expect(out.current.events).toEqual([]);
  expect(out.current.loaded).toBe(false);
  dB.resolve({ data: { events: [] } });
  await flush(act);
  expect(out.current.loaded).toBe(true);
});

test("errore di caricamento: stato 'unavailable' con messaggio, nessuna eccezione non gestita", async () => {
  route({ "/events": () => { throw Object.assign(new Error("boom"), { response: { data: { detail: { code: "NO_SESSION", message: "assente" } } } }); }, "/research": { data: { research: null } } });
  await render("SX"); await flush(act);
  expect(out.current.status.state).toBe("unavailable");
  expect(out.current.status.error).toBe("NO_SESSION: assente");
  expect(out.current.loaded).toBe(false);
});

test("createEvent: POST sulla sessione corrente, scheda inserita e ordinata per scoperta poi id", async () => {
  route({ "/events": { data: { events: [eventCard({ event_id: "E2", discovered_at: 20 })] } }, "/research": { data: { research: null } } });
  await render("SA"); await flush(act);
  api.post.mockResolvedValue({ data: eventCard({ event_id: "E1", discovered_at: 10 }) });
  await act(async () => { await out.current.createEvent({ name: "x" }); });
  expect(api.post).toHaveBeenCalledWith("/chart/discovery/sessions/SA/events", { name: "x" });
  expect(out.current.events.map((e) => e.event_id)).toEqual(["E1", "E2"]);
  expect(out.current.status.state).toBe("saved");
});

test("scritture SERIALIZZATE: la seconda parte solo dopo la prima, con la revisione aggiornata", async () => {
  route({ "/events": { data: { events: [eventCard({ revision: 1 })] } }, "/research": { data: { research: null } } });
  await render("SA"); await flush(act);
  const d1 = defer();
  api.put.mockImplementationOnce(() => d1.promise).mockImplementationOnce(async () => ({ data: eventCard({ revision: 3, name: "due" }) }));
  let p1, p2;
  await act(async () => { p1 = out.current.updateEvent("E1", { name: "uno" }); p2 = out.current.updateEvent("E1", { name: "due" }); });
  expect(api.put).toHaveBeenCalledTimes(1);                                        // la seconda attende
  expect(out.current.status.state).toBe("saving");
  d1.resolve({ data: eventCard({ revision: 2, name: "uno" }) });
  await act(async () => { await p1; await p2; });
  expect(api.put).toHaveBeenCalledTimes(2);
  expect(api.put.mock.calls[0][1]).toMatchObject({ name: "uno", expected_revision: 1 });
  expect(api.put.mock.calls[1][1]).toMatchObject({ name: "due", expected_revision: 2 });   // revisione attesa = quella appena restituita
  expect(out.current.events[0].name).toBe("due");
});

test("un errore di scrittura rigetta la promessa, imposta lo stato 'error' e NON blocca le scritture successive", async () => {
  route({ "/events": { data: { events: [eventCard()] } }, "/research": { data: { research: null } } });
  await render("SA"); await flush(act);
  api.put.mockRejectedValueOnce(Object.assign(new Error("x"), { response: { data: { detail: "REVISION_CONFLICT" } } }))
    .mockResolvedValueOnce({ data: eventCard({ revision: 2 }) });
  await act(async () => { await expect(out.current.updateEvent("E1", { name: "a" })).rejects.toBeTruthy(); });
  expect(out.current.status).toMatchObject({ state: "error", error: "REVISION_CONFLICT" });
  await act(async () => { await out.current.updateEvent("E1", { name: "b" }); });
  expect(out.current.status.state).toBe("saved");
});

test("updateEvent su scheda inesistente: errore esplicito, nessuna richiesta", async () => {
  route({ "/events": { data: { events: [] } }, "/research": { data: { research: null } } });
  await render("SA"); await flush(act);
  await act(async () => { await expect(out.current.updateEvent("NOPE", { name: "a" })).rejects.toThrow("evento non presente"); });
  expect(api.put).not.toHaveBeenCalled();
});

test("archiveEvent rimuove la scheda archiviata dall'elenco attivo", async () => {
  route({ "/events": { data: { events: [eventCard()] } }, "/research": { data: { research: null } } });
  await render("SA"); await flush(act);
  api.post.mockResolvedValue({ data: eventCard({ status: "ARCHIVED", revision: 2 }) });
  await act(async () => { await out.current.archiveEvent("E1"); });
  expect(api.post.mock.calls[0][0]).toBe("/chart/discovery/sessions/SA/events/E1/archive");
  expect(api.post.mock.calls[0][1]).toEqual({ expected_revision: 1 });
  expect(out.current.events).toEqual([]);
});

test("persistenza dello stato di ricerca: saveResearch invia il corpo e aggiorna lo stato; reload lo rilegge", async () => {
  let saved = null;
  route({ "/events": { data: { events: [] } }, "/research": () => ({ data: { research: saved } }) });
  await render("SA"); await flush(act);
  api.put.mockImplementation(async (_u, body) => { saved = body; return { data: { research: body } }; });
  await act(async () => { await out.current.saveResearch({ dataset_id: "SYN-A", layout: { count: 2 } }); });
  expect(api.put.mock.calls[0][0]).toBe("/chart/discovery/sessions/SA/research");
  expect(out.current.research).toEqual({ dataset_id: "SYN-A", layout: { count: 2 } });
  await act(async () => { await out.current.reload(); });
  expect(out.current.research.layout.count).toBe(2);
});

test("compare costruisce l'URL con gli id e non modifica lo stato", async () => {
  route({ "/events": { data: { events: [] } }, "/research": { data: { research: null } }, "/compare": { data: { rows: [] } } });
  await render("SA"); await flush(act);
  await act(async () => { await out.current.compare(["E1", "E2"]); });
  expect(api.get).toHaveBeenLastCalledWith("/chart/discovery/sessions/SA/compare?ids=E1,E2");
});

test("dopo lo smontaggio una risposta tardiva non provoca aggiornamenti di stato", async () => {
  const d = defer();
  route({ "/events": () => d.promise, "/research": { data: { research: null } } });
  const err = jest.spyOn(console, "error").mockImplementation(() => {});
  await render("SA");
  await act(async () => root.unmount());
  d.resolve({ data: { events: [eventCard()] } });
  await Promise.resolve();
  expect(err).not.toHaveBeenCalled();
  err.mockRestore();
  root = createRoot(host);                       // per l'afterEach
});

test("funzioni pure: tipo di pivot dal campo della candela, durata leggibile, campi scrivibili senza epistemic_mode", () => {
  expect(pivotKindFromAnchor({ ref: { field: "high" }, price: 1 })).toBe("HIGH");
  expect(pivotKindFromAnchor({ ref: { field: "low" }, price: 1 })).toBe("LOW");
  expect(pivotKindFromAnchor({ ref: {}, price: 108 }, { high: 110, low: 100 })).toBe("HIGH");
  expect(pivotKindFromAnchor({ ref: {}, price: 102 }, { high: 110, low: 100 })).toBe("LOW");
  expect(formatSpan(90060)).toBe("1g 1h 1m");
  expect(formatSpan(-3600)).toBe("1h 0m");
  expect(WRITABLE).not.toContain("epistemic_mode");
  expect(WRITABLE).not.toContain("author");
  expect(WRITABLE).not.toContain("validation_status");
});

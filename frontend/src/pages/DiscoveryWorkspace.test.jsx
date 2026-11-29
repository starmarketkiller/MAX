// FINAL-FIX-01 — DiscoveryWorkspace: dataset/simbolo/timeframe coerenti, sincronizzazione selettiva senza cicli, navigazione verso eventi lontani, coerenza evento-grafici,
// persistenza e ripristino della ricerca, errori. I pane, la vista generale e il pannello sono sostituiti da stub che espongono le proprieta' ricevute; useDiscovery e' reale
// (API simulata). Fixture SINTETICHE. Le verifiche nel browser reale restano separate e complementari.
import React, { act } from "react";
import { createRoot } from "react-dom/client";

const mockStubs = { panes: {}, overview: null, panel: null, session: { sessionId: "S1", session: { name: "sessione" }, geoms: [] } };

jest.mock("@/components/ChartPane", () => {
  const R = require("react");
  return {
    __esModule: true,
    default: function MockChartPane(p) {
      const slot = (mockStubs.panes[p.paneId] = mockStubs.panes[p.paneId] || { bars: [{ time: 1 }], range: null });
      slot.props = p;
      R.useEffect(() => {
        const fake = {
          paneId: p.paneId, tf: p.tf, getBars: () => slot.bars, getRange: jest.fn(() => slot.range), setRange: jest.fn(() => true), setCrosshairTime: jest.fn(),
          focusRange: jest.fn(async () => true), setPending: jest.fn(), shiftBy: jest.fn(), toTail: jest.fn(), anchored: () => null,
        };
        slot.fake = fake;
        p.registry.current[p.paneId] = fake;
        return () => { if (p.registry.current[p.paneId] === fake) delete p.registry.current[p.paneId]; };
      }, [p.paneId, p.tf, p.registry]);          // come il pane reale: si ri-registra al cambio di timeframe
      return R.createElement("div", { "data-testid": `pane-${p.index}`, "data-source": p.source, "data-symbol": p.symbol, "data-tf": p.tf, "data-linked": String(p.linked) });
    },
  };
});
jest.mock("@/components/OverviewStrip", () => ({ __esModule: true, default: (p) => { mockStubs.overview = p; return null; } }));
jest.mock("@/components/DiscoveryPanel", () => ({ __esModule: true, default: (p) => { mockStubs.panel = p; return null; } }));
jest.mock("@/lib/geometry/useGeometrySession", () => ({ __esModule: true, default: () => mockStubs.session, errText: (e) => (e && e.message) || "errore" }));
jest.mock("@/lib/theme", () => ({ useTheme: () => ({ theme: "light" }) }));
jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn(), put: jest.fn() } }));

import api from "@/lib/api";
import DiscoveryWorkspace from "./DiscoveryWorkspace";
import { T0, SOURCE_A, SOURCE_B, eventCard, defer } from "@/test/multichart.fixtures";

let root; let host; let research; let events; let sourcesReply; let puts;
const pp = (pid) => mockStubs.panes[pid].props;
const fk = (pid) => mockStubs.panes[pid].fake;
const q = (id) => host.querySelector(`[data-testid="${id}"]`);
const adv = (ms) => act(async () => { jest.advanceTimersByTime(ms); });
const flush = async (n = 6) => { for (let i = 0; i < n; i += 1) await act(async () => { await Promise.resolve(); }); };
const setSel = (id, v) => act(async () => { const e = q(id); e.value = v; e.dispatchEvent(new Event("change", { bubbles: true })); });
const click = (id) => act(async () => { q(id).click(); });
const E1 = eventCard({ event_id: "E1", name: "vicino", pivot: { t: T0 + 100 * 14400, price: 1100, kind: "HIGH" }, timeframe_observation: "H4" });
const E2 = eventCard({ event_id: "E2", name: "lontano", pivot: { t: T0 + 5000 * 14400, price: 1900, kind: "LOW" }, timeframe_observation: "H4", discovered_at: T0 + 1 });

async function mount() {
  await act(async () => { root.render(<DiscoveryWorkspace />); });
  await flush();
}

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(new Date("2026-01-01T00:00:00Z"));
  mockStubs.panes = {}; mockStubs.overview = null; mockStubs.panel = null; mockStubs.session = { sessionId: "S1", session: { name: "sessione" }, geoms: [] };
  research = null; events = [E1, E2]; puts = [];
  sourcesReply = { data: { status: "AVAILABLE", sources: [SOURCE_A, SOURCE_B], default_source: "SYN-A" } };
  api.get.mockReset(); api.put.mockReset(); api.post.mockReset();
  api.get.mockImplementation(async (url) => {
    if (url.startsWith("/chart/sources")) { if (sourcesReply instanceof Error) throw sourcesReply; return sourcesReply; }
    if (url.endsWith("/events")) return { data: { events } };
    if (url.endsWith("/research")) return { data: { research } };
    throw new Error("unexpected " + url);
  });
  api.put.mockImplementation(async (url, body) => { puts.push({ url, body }); research = body; return { data: { research: body } }; });
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); jest.useRealTimers(); });

// ------------------------------------------------------------------ fonti, dataset, simbolo, timeframe
describe("dataset, simbolo e timeframe coerenti", () => {
  test("carica le fonti autorizzate, sceglie il default e passa ai pane source/simbolo/tf effettivi", async () => {
    await mount();
    expect([...q("ws-source").options].map((o) => o.value)).toEqual(["SYN-A", "SYN-B"]);
    expect(q("ws-source").value).toBe("SYN-A");
    expect([pp("p0").source, pp("p0").symbol, pp("p0").tf]).toEqual(["SYN-A", "GOLD", "H4"]);
    expect(pp("p0").tfs).toEqual(SOURCE_A.timeframes);
  });

  test("cambio dataset: il simbolo viene ricondotto a un alias del nuovo dataset e il timeframe a uno disponibile, in modo SINCRONO (nessuna richiesta incoerente)", async () => {
    await mount();
    await setSel("ws-source", "SYN-B");
    expect(pp("p0").source).toBe("SYN-B");
    expect(pp("p0").symbol).toBe("XAUUSD");                                           // SYN-B non ha l'alias GOLD
    expect(pp("p0").tf).toBe("H1");                                                   // SYN-B non ha H4: ripiega sull'ultimo disponibile
    expect([...q("ws-symbol").options].map((o) => o.value)).toEqual(["XAUUSD"]);
    await adv(0); await flush();
    expect(pp("p0").tf).toBe("H1");
  });

  test("tutti i pane ripiegano su timeframe del dataset quando questo non li contiene", async () => {
    await mount();
    await click("ws-layout-4");
    await setSel("ws-source", "SYN-B");
    for (const pid of ["p0", "p1", "p2", "p3"]) expect(["M5", "H1"]).toContain(pp(pid).tf);
  });

  test("simbolo sincronizzato: tutti i pane usano il simbolo globale; sincronizzazione spenta: ogni pane puo' averne uno proprio, ereditando quello corrente", async () => {
    await mount();
    await click("ws-layout-2");
    expect([pp("p0").symbol, pp("p1").symbol]).toEqual(["GOLD", "GOLD"]);
    await setSel("ws-symbol", "XAUUSD");
    expect([pp("p0").symbol, pp("p1").symbol]).toEqual(["XAUUSD", "XAUUSD"]);
    await click("ws-sync-symbol");                                                     // spenta: ereditano XAUUSD
    expect(pp("p1").symbolLocked).toBe(false);
    expect([pp("p0").symbol, pp("p1").symbol]).toEqual(["XAUUSD", "XAUUSD"]);
    await act(async () => { pp("p1").onSymbol(1, "GOLD"); });
    expect([pp("p0").symbol, pp("p1").symbol]).toEqual(["XAUUSD", "GOLD"]);
  });

  test("errore nel caricamento delle fonti: messaggio visibile, nessun pane con dati sintetici", async () => {
    sourcesReply = new Error("rete giu'");
    await mount();
    expect(q("ws-error").textContent).toBe("rete giu'");
    expect(pp("p0").source).toBe("");
  });

  test("nessuna fonte disponibile: messaggio esplicito 'nessun dato sintetico'", async () => {
    sourcesReply = { data: { status: "NOT_AVAILABLE", sources: [], reason: "NO_DATASETS" } };
    await mount();
    expect(q("ws-error").textContent).toMatch(/Nessuna fonte dati reale disponibile \(NO_DATASETS\)/);
    expect(q("ws-error").textContent).toMatch(/Nessun dato sintetico/);
  });
});

// ------------------------------------------------------------------ cambio timeframe
test("cambio timeframe di un pane: la finestra temporale corrente viene salvata (setPending) PRIMA del cambio e il pane riceve il nuovo tf", async () => {
  await mount();
  mockStubs.panes.p0.range = { from: T0 + 1000, to: T0 + 9000 };
  const before = fk("p0");
  await act(async () => { pp("p0").onTf(0, "M15"); });
  expect(before.setPending).toHaveBeenCalledWith({ from: T0 + 1000, to: T0 + 9000 });
  expect(pp("p0").tf).toBe("M15");
});

test("cambio timeframe senza intervallo noto: nessun setPending, il pane cambia comunque", async () => {
  await mount();
  const before = fk("p0");
  await act(async () => { pp("p0").onTf(0, "H1"); });
  expect(before.setPending).not.toHaveBeenCalled();
  expect(pp("p0").tf).toBe("H1");
});

// ------------------------------------------------------------------ sincronizzazione selettiva e assenza di cicli
describe("sincronizzazione selettiva", () => {
  const R = { from: T0 + 100, to: T0 + 9100 };
  beforeEach(async () => { await mount(); await click("ws-layout-3"); });

  test("la finestra di un pane collegato viene applicata esattamente UNA volta agli altri collegati, mai al pane che l'ha emessa", async () => {
    await act(async () => { pp("p0").onRange("p0", R); });
    expect(fk("p1").setRange).toHaveBeenCalledTimes(1);
    expect(fk("p1").setRange).toHaveBeenCalledWith(R);
    expect(fk("p2").setRange).toHaveBeenCalledTimes(1);
    expect(fk("p0").setRange).not.toHaveBeenCalled();                                  // nessun eco verso la sorgente: nessun ciclo
  });

  test("un pane non collegato non riceve ne' invia finestre", async () => {
    await act(async () => { pp("p1").onLinked(1, false); });
    await act(async () => { pp("p0").onRange("p0", R); });
    expect(fk("p1").setRange).not.toHaveBeenCalled();
    expect(fk("p2").setRange).toHaveBeenCalledTimes(1);
    await act(async () => { pp("p1").onRange("p1", R); });                             // emesso da un pane scollegato
    expect(fk("p0").setRange).not.toHaveBeenCalled();
    expect(fk("p2").setRange).toHaveBeenCalledTimes(1);
  });

  test("sincronizzazione della finestra disattivata: nessuna propagazione; il crosshair resta indipendente", async () => {
    await click("ws-sync-time_range");
    await act(async () => { pp("p0").onRange("p0", R); });
    expect(fk("p1").setRange).not.toHaveBeenCalled();
    await act(async () => { pp("p0").onCrosshair("p0", T0 + 5); });
    expect(fk("p1").setCrosshairTime).toHaveBeenCalledWith(T0 + 5);
    expect(fk("p0").setCrosshairTime).not.toHaveBeenCalled();
  });

  test("crosshair disattivato: nessuna propagazione del crosshair; la finestra si", async () => {
    await click("ws-sync-crosshair");
    await act(async () => { pp("p0").onCrosshair("p0", T0 + 5); });
    expect(fk("p1").setCrosshairTime).not.toHaveBeenCalled();
    await act(async () => { pp("p0").onRange("p0", R); });
    expect(fk("p1").setRange).toHaveBeenCalledTimes(1);
  });

  test("pane oltre il layout corrente (3 di 4): il quarto non esiste e non riceve nulla", async () => {
    expect(mockStubs.panes.p3).toBeUndefined();
    await act(async () => { pp("p0").onRange("p0", R); });
    expect(Object.keys(mockStubs.panes).sort()).toEqual(["p0", "p1", "p2"]);
  });

  test("crosshair nullo (uscita dal grafico) viene propagato come null", async () => {
    await act(async () => { pp("p0").onCrosshair("p0", null); });
    expect(fk("p1").setCrosshairTime).toHaveBeenCalledWith(null);
  });
});

// ------------------------------------------------------------------ navigazione verso eventi (anche lontani)
describe("navigazione verso gli eventi", () => {
  beforeEach(async () => { await mount(); await click("ws-layout-3"); await act(async () => { pp("p0").onLinked(0, true); }); });
  const W = { H4: 14400, M15: 900, M5: 300 };

  test("goTo: ogni pane riceve una finestra PROPRIA proporzionata al suo timeframe (70 prima / 30 dopo per default)", async () => {
    await act(async () => { mockStubs.panel.nav.goTo(E1); });
    const t = E1.pivot.t;
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.H4, to: t + 30 * W.H4 });
    expect(fk("p1").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.M15, to: t + 30 * W.M15 });
    expect(fk("p2").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.M5, to: t + 30 * W.M5 });
  });

  test("la finestra pre/post modificata dall'utente viene usata alla navigazione successiva (nessun valore fisso)", async () => {
    await act(async () => { mockStubs.panel.setEventWindow({ pre: 10, post: 5 }); });
    await act(async () => { mockStubs.panel.nav.goTo(E1); });
    const t = E1.pivot.t;
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: t - 10 * W.H4, to: t + 5 * W.H4 });
  });

  test("evento LONTANO scelto dalla vista generale: selezionato e raggiunto su tutti i pane con la sua finestra", async () => {
    await act(async () => { mockStubs.overview.onSelectEvent("E2"); });
    expect(mockStubs.panel.selectedEventId).toBe("E2");
    const t = E2.pivot.t;
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.H4, to: t + 30 * W.H4 });
    expect(fk("p1").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.M15, to: t + 30 * W.M15 });
  });

  test("COERENZA evento-grafici: l'evento selezionato, il marcatore evidenziato e la finestra dei grafici si riferiscono sempre allo stesso evento", async () => {
    await act(async () => { mockStubs.overview.onSelectEvent("E1"); });
    await act(async () => { mockStubs.overview.onSelectEvent("E2"); });
    expect(mockStubs.panel.selectedEventId).toBe("E2");
    expect(mockStubs.overview.marks.filter((m) => m.selected).map((m) => m.id)).toEqual(["E2"]);
    const last = fk("p0").focusRange.mock.calls.slice(-1)[0][0];
    expect(last.from + 70 * W.H4).toBe(E2.pivot.t);                                    // l'ultima finestra e' centrata sul pivot di E2, non di E1
    expect(mockStubs.overview.marks.map((m) => m.t)).toEqual([E1.pivot.t, E2.pivot.t]);
  });

  test("selezione di un id inesistente nella vista generale: selezione aggiornata, nessuna navigazione", async () => {
    await act(async () => { mockStubs.overview.onSelectEvent("NOPE"); });
    expect(fk("p0").focusRange).not.toHaveBeenCalled();
  });

  test("dopo goTo la propagazione fra pane e' sospesa per 4 s (ogni scala tiene la sua finestra), poi riprende", async () => {
    await act(async () => { mockStubs.panel.nav.goTo(E1); });
    await act(async () => { pp("p0").onRange("p0", { from: 1, to: 2 }); });
    expect(fk("p1").setRange).not.toHaveBeenCalled();                                  // entro 4 s: sospesa
    await adv(4001);
    await act(async () => { pp("p0").onRange("p0", { from: 3, to: 4 }); });
    expect(fk("p1").setRange).toHaveBeenCalledWith({ from: 3, to: 4 });                // dopo: ripresa
  });

  test("goToEpoch (clic sulla vista generale): solo i pane collegati, larghezza della vista corrente conservata, centrata sull'istante", async () => {
    mockStubs.panes.p0.range = { from: T0, to: T0 + 4000 };
    await act(async () => { pp("p1").onLinked(1, false); });
    await act(async () => { mockStubs.overview.onGoto(T0 + 100_000); });
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: T0 + 100_000 - 2000, to: T0 + 100_000 + 2000 });
    expect(fk("p1").focusRange).not.toHaveBeenCalled();
    expect(fk("p2").focusRange).toHaveBeenCalledWith({ from: T0 + 100_000 - 50 * 300, to: T0 + 100_000 + 50 * 300 });   // senza vista: 100 barre del suo tf
  });

  test("'vai a' con data valida: UTC interpretato correttamente; non valida: messaggio, nessuna navigazione", async () => {
    await act(async () => { const i = q("ws-goto-input"); i.value = "2024-01-02 03:04"; i.dispatchEvent(new Event("input", { bubbles: true })); });
    const setVal = async (v) => act(async () => { const i = q("ws-goto-input"); const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set; set.call(i, v); i.dispatchEvent(new Event("input", { bubbles: true })); });
    await setVal("non-una-data");
    await click("ws-goto");
    expect(q("ws-note").textContent).toMatch(/Data non valida/);
    expect(fk("p0").focusRange).not.toHaveBeenCalled();
    await setVal("2024-01-02 03:04");
    await click("ws-goto");
    const mid = Date.UTC(2024, 0, 2, 3, 4) / 1000;
    const a = fk("p0").focusRange.mock.calls[0][0];
    expect((a.from + a.to) / 2).toBe(mid);
    expect(q("ws-note")).toBeNull();
  });

  test("intervallo: non valido (inizio >= fine) = messaggio; valido = salvato e applicato al primo grafico", async () => {
    const setIn = async (id, v) => act(async () => { const i = q(id); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(i, v); i.dispatchEvent(new Event("input", { bubbles: true })); });
    await setIn("ws-interval-from", "2024-02-01"); await setIn("ws-interval-to", "2024-01-01");
    await click("ws-interval-apply");
    expect(q("ws-note").textContent).toMatch(/Intervallo non valido/);
    expect(fk("p0").focusRange).not.toHaveBeenCalled();
    await setIn("ws-interval-to", "2024-03-01 12:30");
    await click("ws-interval-apply");
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: Date.UTC(2024, 1, 1) / 1000, to: Date.UTC(2024, 2, 1, 12, 30) / 1000 });
    expect(q("ws-note")).toBeNull();
  });

  test("'tutto lo storico caricato': intervallo = prima e ultima barra del primo pane", async () => {
    mockStubs.panes.p0.bars = [{ time: 1000 }, { time: 2000 }, { time: 3000 }];
    await click("ws-interval-all");
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: 1000, to: 3001 });
  });

  test("apertura multiscala: aspetta che TUTTI i pane abbiano dati e timeframe richiesto, poi naviga; i pane partono scollegati con scale diverse", async () => {
    mockStubs.panes.p1.bars = [];                                                      // M15 non ancora caricato
    await act(async () => { mockStubs.panel.nav.openMultiscale(E1); });
    expect([pp("p0").tf, pp("p1").tf, pp("p2").tf]).toEqual(["H4", "M15", "M5"]);
    expect([pp("p0").linked, pp("p1").linked, pp("p2").linked]).toEqual([false, false, false]);
    await adv(500);
    expect(fk("p0").focusRange).not.toHaveBeenCalled();                                // in attesa dei dati
    mockStubs.panes.p1.bars = [{ time: 1 }];
    await act(async () => { pp("p1").onLoaded("p1", { tf: "M15", n: 1 }); });          // il caricamento termina: riprova
    await adv(301);
    const t = E1.pivot.t;
    expect(fk("p0").focusRange).toHaveBeenCalledWith({ from: t - 70 * W.H4, to: t + 30 * W.H4 });
    expect(fk("p1").focusRange).toHaveBeenCalledTimes(1);
    expect(fk("p2").focusRange).toHaveBeenCalledTimes(1);
  });

  test("apertura multiscala su dataset senza scale inferiori: usa solo quelle disponibili", async () => {
    await setSel("ws-source", "SYN-B");                                                // M5 e H1
    await act(async () => { mockStubs.panel.nav.openMultiscale(eventCard({ timeframe_observation: "H1" })); });
    expect(pp("p0").tf).toBe("H1");
    expect(pp("p1").tf).toBe("M5");
    expect(q("pane-2")).toBeNull();                                                    // solo 2 pane renderizzati
  });
});

// ------------------------------------------------------------------ persistenza e ripristino
describe("persistenza e ripristino della ricerca", () => {
  const SAVED = { name: "r", dataset_id: "SYN-B", symbol: "XAUUSD", interval: { from_t: T0, to_t: T0 + 86400 }, units: { pip_size: 0.01, point: null, tick_size: null }, event_window: { pre: 5, post: 2 },
    layout: { count: 2, charts: [{ tf: "H1", linked: true }, { tf: "M5", linked: false }], sync: { time_range: false, crosshair: true, symbol: true } }, focus_event_id: "E2" };

  test("ripristina layout, sincronizzazione, unita', finestra pre/post, dataset, simbolo, intervallo ed evento in studio", async () => {
    research = SAVED;
    await mount();
    expect(q("ws-source").value).toBe("SYN-B");
    expect(Object.keys(mockStubs.panes).sort()).toEqual(["p0", "p1"]);
    expect([pp("p0").tf, pp("p0").linked, pp("p1").tf, pp("p1").linked]).toEqual(["H1", true, "M5", false]);
    expect(q("ws-sync-time_range").checked).toBe(false);
    expect(mockStubs.panel.units.pip_size).toBe(0.01);
    expect(mockStubs.panel.eventWindow).toEqual({ pre: 5, post: 2 });
    expect(mockStubs.panel.selectedEventId).toBe("E2");
    expect(q("ws-interval-from").value).toBe("1970-01-01 00:00".replace("1970-01-01 00:00", new Date(T0 * 1000).toISOString().replace("T", " ").slice(0, 16)));
  });

  test("senza ricerca salvata: valori di default, nessun ripristino", async () => {
    await mount();
    expect(Object.keys(mockStubs.panes)).toEqual(["p0"]);
    expect(mockStubs.panel.eventWindow).toEqual({ pre: 70, post: 30 });
    expect(mockStubs.panel.selectedEventId).toBeNull();
  });

  test("dataset salvato non piu' disponibile: si usa il default, senza errori", async () => {
    research = { ...SAVED, dataset_id: "SYN-SPARITO" };
    await mount();
    expect(q("ws-source").value).toBe("SYN-A");
    expect(q("ws-error")).toBeNull();
  });

  test("ripristino UNA sola volta per sessione: le modifiche dell'utente non vengono annullate dal salvataggio automatico", async () => {
    research = SAVED;
    await mount();
    api.put.mockImplementation(async (url, body) => { puts.push({ url, body }); return { data: { research: JSON.parse(JSON.stringify(SAVED)) } }; });     // il server restituisce lo stato VECCHIO (nuovo oggetto: l'effetto di ripristino rivaluta): non deve riapplicarlo
    const shown = () => host.querySelectorAll('[data-testid^="pane-"]').length;          // pane realmente renderizzati (gli slot degli stub restano)
    await click("ws-layout-4");
    expect(shown()).toBe(4);
    await adv(600); await flush();
    expect(puts.length).toBeGreaterThan(0);
    expect(shown()).toBe(4);                                                              // la risposta (stato vecchio) non riapplica il ripristino
    await adv(600); await flush();
    expect(shown()).toBe(4);
  });

  test("salvataggio automatico con debounce: molte modifiche ravvicinate = UNA sola scrittura con lo stato finale e solo i pane visibili", async () => {
    research = SAVED;
    await mount();
    puts.length = 0;
    await click("ws-layout-3"); await click("ws-layout-1"); await click("ws-layout-3");
    await adv(300);
    expect(puts).toHaveLength(0);                                                      // debounce non ancora scaduto
    await adv(300); await flush();
    expect(puts).toHaveLength(1);
    const b = puts[0].body;
    expect(puts[0].url).toBe("/chart/discovery/sessions/S1/research");
    expect(b).toMatchObject({ dataset_id: "SYN-B", symbol: "XAUUSD", event_window: { pre: 5, post: 2 }, focus_event_id: "E2" });
    expect(b.layout.count).toBe(3);
    expect(b.layout.charts).toHaveLength(3);
    expect(b.layout.charts[0]).toEqual({ tf: "H1", linked: true });
    expect(Object.keys(b)).not.toContain("epistemic_mode");
  });

  test("nessun salvataggio prima del ripristino (non sovrascrive la ricerca esistente con i default)", async () => {
    const d = defer();
    api.get.mockImplementation(async (url) => {
      if (url.startsWith("/chart/sources")) return sourcesReply;
      if (url.endsWith("/events")) return d.promise.then(() => ({ data: { events } }));
      return { data: { research: SAVED } };
    });
    await mount();
    await adv(1500); await flush();
    expect(puts).toHaveLength(0);
    d.resolve(); await flush();
    expect(q("ws-source").value).toBe("SYN-B");
  });

  test("scrittura fallita: l'interfaccia resta utilizzabile e lo stato di errore e' esposto al pannello", async () => {
    research = SAVED;
    await mount();
    api.put.mockImplementation(async () => { throw new Error("DB_LOCKED"); });
    await click("ws-layout-1");
    await adv(600); await flush();
    expect(mockStubs.panel.status.state).toBe("error");
    expect(mockStubs.panel.status.error).toBe("DB_LOCKED");
    expect(q("ws-layout-1")).not.toBeNull();
  });

  test("cambio di sessione: la ricerca della nuova sessione viene ripristinata (e quella vecchia non e' mescolata)", async () => {
    research = SAVED;
    await mount();
    expect(Object.keys(mockStubs.panes)).toHaveLength(2);
    research = { ...SAVED, name: "altra", layout: { count: 3, charts: [{ tf: "H4", linked: true }, { tf: "M15", linked: true }, { tf: "M5", linked: true }], sync: { time_range: true, crosshair: true, symbol: true } }, dataset_id: "SYN-A", symbol: "GOLD" };
    mockStubs.session = { sessionId: "S2", session: { name: "due" }, geoms: [] };
    mockStubs.panes = {};
    await mount();
    await flush();
    expect(Object.keys(mockStubs.panes).sort()).toEqual(["p0", "p1", "p2"]);
    expect(q("ws-source").value).toBe("SYN-A");
  });
});

// ------------------------------------------------------------------ scelta del pivot e creazione della scheda
describe("coerenza tra punto scelto sul grafico e scheda creata", () => {
  beforeEach(async () => { await mount(); });
  const anchor = { t: T0 + 777, price: 1234.5, ref: { kind: "CANDLE", field: "high", bar_t: T0 + 700 } };
  const info = { bars: [{ time: T0 + 700, high: 1240, low: 1200 }], tf: "H4", paneId: "p0", meta: { dataset_id: "SYN-A", feed_kind: "SYNTHETIC_TEST_FIXTURE", clock_basis: "TERMINAL_CLOCK (synthetic)" } };

  test("pivot scelto: tipo dedotto dal campo della candela, timeframe/dataset del pane di origine, strumento torna a 'select'", async () => {
    await act(async () => { pp("p0").onPick("pick:pivot", anchor, info); });
    expect(mockStubs.panel.draft.pivot).toEqual(anchor);
    expect(mockStubs.panel.draft.kind).toBe("HIGH");
    expect(mockStubs.panel.draft.tf).toBe("H4");
    expect(mockStubs.panel.tool).toBe("select");
  });

  test("createFromDraft: la scheda usa i valori del punto scelto, la scheda diventa quella selezionata e la bozza si svuota", async () => {
    await act(async () => { pp("p0").onPick("pick:pivot", anchor, info); });
    await act(async () => { pp("p0").onPick("pick:origin", { t: T0, price: 1000, ref: { kind: "FREE" } }, info); });
    api.post.mockResolvedValue({ data: eventCard({ event_id: "ENEW", name: "nuova" }) });
    await act(async () => { await mockStubs.panel.createFromDraft({ name: "nuova", outcome: "REVERSAL" }); });
    const [url, body] = api.post.mock.calls[0];
    expect(url).toBe("/chart/discovery/sessions/S1/events");
    expect(body).toMatchObject({ name: "nuova", dataset_id: "SYN-A", symbol: "GOLD", timeframe_observation: "H4", outcome: "REVERSAL", pivot: { t: anchor.t, price: anchor.price, kind: "HIGH" }, origin: { t: T0, price: 1000 }, destination: null });
    expect(body).not.toHaveProperty("author");
    expect(body).not.toHaveProperty("epistemic_mode");
    expect(mockStubs.panel.selectedEventId).toBe("ENEW");
    expect(mockStubs.panel.draft).toEqual({});
  });

  test("createFromDraft senza pivot: errore esplicito, nessuna richiesta", async () => {
    await act(async () => { await expect(mockStubs.panel.createFromDraft({ name: "x", outcome: "REVERSAL" })).rejects.toThrow(/Scegli prima il pivot/); });
    expect(api.post).not.toHaveBeenCalled();
  });

  test("struttura senza scheda selezionata: messaggio all'utente, nessuna scrittura", async () => {
    await act(async () => { pp("p0").onPick("pick:struct_origin", anchor, info); });
    expect(mockStubs.panel.tool).toBe("pick:struct_dest");
    await act(async () => { pp("p0").onPick("pick:struct_dest", { ...anchor, t: anchor.t + 5 }, info); });
    expect(q("ws-note").textContent).toBe("Seleziona prima una scheda evento.");
    expect(api.put).not.toHaveBeenCalled();
  });
});

// ------------------------------------------------------------------ vista generale
test("l'intervallo visibile del primo grafico viene letto a intervalli e passato alla vista generale (senza aggiornamenti inutili)", async () => {
  await mount();
  mockStubs.panes.p0.range = { from: T0, to: T0 + 5000 };
  await adv(500);
  expect(mockStubs.overview.viewRange).toEqual({ from: T0, to: T0 + 5000 });
  const ref = mockStubs.overview.viewRange;
  await adv(500);
  expect(mockStubs.overview.viewRange).toBe(ref);                                      // stesso oggetto: nessun nuovo render
});

// FINAL-FIX-01 — ChartPane: caricamento asincrono, cambio timeframe/dataset/simbolo, risposte obsolete, paginazione, navigazione verso eventi lontani, assenza di echi, errori.
// Fixture SINTETICHE (src/test/multichart.fixtures.js): nessun dataset locale. Le verifiche nel browser reale restano separate e complementari.
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("lightweight-charts", () => {
  const h = {};
  h.series = { setData: jest.fn() };
  h.ts = { fitContent: jest.fn(), setVisibleLogicalRange: jest.fn(), getVisibleLogicalRange: jest.fn(), setVisibleRange: jest.fn(), getVisibleRange: jest.fn(),
    subscribeVisibleTimeRangeChange: jest.fn(), subscribeVisibleLogicalRangeChange: jest.fn() };
  h.chart = { addSeries: jest.fn(), timeScale: () => h.ts, resize: jest.fn(), remove: jest.fn(), subscribeCrosshairMove: jest.fn(), setCrosshairPosition: jest.fn(), clearCrosshairPosition: jest.fn() };
  return { createChart: jest.fn(), CandlestickSeries: {}, __h: h };
});
jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn() } }));
jest.mock("@/components/GeometryLayer", () => ({ __esModule: true, default: () => null }));

import api from "@/lib/api";
import ChartPane from "./ChartPane";
import { T0, bars, envelope, defer } from "@/test/multichart.fixtures";

const H = require("lightweight-charts").__h;
const TFS = ["M1", "M5", "M15", "H1", "H4"];
let root; let host; let reqs; let now;
let props;
let registry;

const tick = (ms = 0) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const flush = async (n = 5) => { for (let i = 0; i < n; i += 1) await act(async () => { await Promise.resolve(); }); };
const q = (id) => host.querySelector(`[data-testid="${id}"]`);
const reg = () => registry.current.p0;
const last = (fn) => fn.mock.calls[fn.mock.calls.length - 1];
const urlOf = (i) => new URL("http://x" + reqs[i].url.replace(/^\/chart/, "/chart"));
const param = (i, k) => urlOf(i).searchParams.get(k);

function mount(over = {}) {
  props = {
    paneId: "p0", index: 0, source: "SYN-A", symbol: "GOLD", tf: "M15", tfs: TFS, onTf: jest.fn(), symbols: ["GOLD", "XAUUSD"], onSymbol: jest.fn(), symbolLocked: false, linked: true,
    onLinked: jest.fn(), dark: false, registry, onRange: jest.fn(), onCrosshair: jest.fn(), onLoaded: jest.fn(), shared: {}, onPick: jest.fn(), ...over,
  };
  return act(async () => { root.render(<ChartPane {...props} />); });
}
const rerender = (over) => { props = { ...props, ...over }; return act(async () => { root.render(<ChartPane {...props} />); }); };
const respond = async (i, env) => { await act(async () => { reqs[i].resolve(env); }); await flush(); };
const fail = async (i, err) => { await act(async () => { reqs[i].reject(err); }); await flush(); };
const step = (tf) => ({ M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400 }[tf]);
const env = (tf, n, start = T0, over = {}) => envelope({ timeframe: tf, bars: bars(n, start, step(tf)), ...over });
const lastSetData = () => last(H.series.setData)[0];

// porta il pane nello stato ANCORATO attraverso il percorso reale: dato recente con piu' storico, destinazione molto piu' vecchia -> 4 pagine all'indietro -> riancoraggio.
// Al ritorno la richiesta ancorata (indice 5) e' in volo.
async function anchorFar() {
  await mount();
  await respond(0, env("M15", 20, T0 + 10_000 * 900, { has_more: true, next_before: T0 + 10_000 * 900 }));
  const target = { from: T0, to: T0 + 40 * 900 };
  let p;
  await act(async () => { p = reg().focusRange(target); });
  for (let k = 1; k <= 4; k += 1) await respond(k, env("M15", 10, T0 + (10_000 - 10 * k) * 900, { has_more: true, next_before: T0 + (10_000 - 10 * k) * 900 }));
  await act(async () => { await p; });
  return { target, end: Math.round(target.to + (target.to - target.from) * 0.3) };
}

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  reqs = []; now = 1_000_000; registry = { current: {} };
  jest.spyOn(Date, "now").mockImplementation(() => now);
  require("lightweight-charts").createChart.mockImplementation(() => H.chart);
  H.chart.addSeries.mockImplementation(() => H.series);
  H.ts.getVisibleLogicalRange.mockImplementation(() => ({ from: 3, to: 100 }));
  api.get.mockImplementation((url, o) => { const d = defer(); reqs.push({ url, signal: o && o.signal, ...d }); return d.promise.then((data) => ({ data })); });
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); jest.restoreAllMocks(); });

// ------------------------------------------------------------------ caricamento
test("carica la coda del dataset: richiesta con source/symbol/tf e limite iniziale, serie popolata, vista sulle ultime barre, onLoaded", async () => {
  await mount();
  expect(reqs).toHaveLength(1);
  expect([param(0, "source"), param(0, "symbol"), param(0, "tf"), param(0, "limit"), param(0, "before")]).toEqual(["SYN-A", "GOLD", "M15", "1500", null]);
  expect(q("pane-strip-0").textContent).toBe("caricamento…");
  await respond(0, env("M15", 300));
  expect(lastSetData()).toHaveLength(300);
  expect(last(H.ts.setVisibleLogicalRange)[0]).toEqual({ from: 140, to: 305 });             // ultime 160 barre + margine
  expect(props.onLoaded).toHaveBeenCalledWith("p0", expect.objectContaining({ tf: "M15", n: 300, source: "SYN-A", symbol: "GOLD" }));
  expect(q("pane-strip-0").textContent).toContain("300 barre");
  expect(q("pane-strip-0").textContent).toContain("inizio dataset");
});

test("PARTIAL e GAP non sono disegnate come barre complete (colori distinti), le COMPLETE restano nude", async () => {
  await mount();
  const e = env("M15", 6);
  e.bars[1].completeness = "PARTIAL"; e.bars[2].completeness = "GAP";
  await respond(0, e);
  const d = lastSetData();
  expect(d[0].color).toBeUndefined();
  expect(d[1].color).toMatch(/100,116,139/);
  expect(d[2].color).toMatch(/245,158,11/);
});

test("non richiede nulla senza source/symbol/tf", async () => {
  await mount({ source: "" });
  expect(reqs).toHaveLength(0);
});

// ------------------------------------------------------------------ cambio timeframe / dataset / simbolo
test("cambio TF: nuova richiesta col nuovo timeframe e la precedente viene annullata (AbortSignal)", async () => {
  await mount();
  const firstSignal = reqs[0].signal;
  await rerender({ tf: "H1" });
  expect(reqs).toHaveLength(2);
  expect(param(1, "tf")).toBe("H1");
  expect(firstSignal.aborted).toBe(true);
});

test("RISPOSTA OBSOLETA: la risposta M15 che arriva dopo il passaggio a H1 non viene applicata, onLoaded solo per H1", async () => {
  await mount();
  await rerender({ tf: "H1" });
  await respond(1, env("H1", 7, T0 + 5000));
  const h1 = lastSetData();
  expect(h1).toHaveLength(7);
  await respond(0, env("M15", 50));                                                     // arriva DOPO: scartata
  expect(lastSetData()).toBe(h1);
  expect(props.onLoaded).toHaveBeenCalledTimes(1);
  expect(props.onLoaded.mock.calls[0][1].tf).toBe("H1");
  expect(q("pane-strip-0").textContent).toContain("7 barre");
});

test("cambio TF CONSERVANDO la posizione temporale: la finestra impostata con setPending viene applicata ai dati del nuovo timeframe (non la coda)", async () => {
  await mount();
  await respond(0, env("M15", 400));
  const view = { from: T0 + 40 * 900, to: T0 + 100 * 900 };
  await act(async () => { reg().setPending(view); });
  await rerender({ tf: "H1" });
  await respond(1, env("H1", 200, T0 - 20 * 3600));                                      // il nuovo timeframe copre la stessa finestra
  expect(last(H.ts.setVisibleRange)[0]).toEqual(view);
  expect(H.ts.setVisibleLogicalRange).toHaveBeenCalledTimes(1);                           // solo la vista iniziale del primo caricamento: nessun salto in coda dopo il cambio
});

test("cambio TF senza finestra impostata: vista sulle ultime barre del nuovo timeframe", async () => {
  await mount();
  await respond(0, env("M15", 400));
  await rerender({ tf: "H1" });
  await respond(1, env("H1", 200));
  expect(last(H.ts.setVisibleLogicalRange)[0]).toEqual({ from: 40, to: 205 });
});

test("risposta con timeframe diverso da quello richiesto: scartata con messaggio, nessuna barra mostrata", async () => {
  await mount();
  await respond(0, env("H4", 5));
  expect(q("pane-error-0").textContent).toMatch(/non coerente/);
  expect(props.onLoaded).not.toHaveBeenCalled();
  expect(lastSetData()).toEqual([]);
});

test("cambio dataset: si riparte dalla coda con il nuovo source; barre e strip precedenti non restano", async () => {
  await mount();
  await respond(0, env("M15", 10, T0, { dataset_id: "SYN-A" }));
  await rerender({ source: "SYN-B", symbol: "XAUUSD", symbols: ["XAUUSD"] });
  expect(reqs).toHaveLength(2);
  expect([param(1, "source"), param(1, "symbol"), param(1, "before")]).toEqual(["SYN-B", "XAUUSD", null]);
  expect(lastSetData()).toEqual([]);                                                    // nessuna barra del dataset precedente durante il caricamento
  await respond(1, env("M15", 4, T0, { dataset_id: "SYN-B" }));
  expect(q("pane-strip-0").textContent).toContain("SYN-B");
  expect(q("pane-strip-0").textContent).toContain("XAUUSD M15");
});

test("cambio simbolo (stesso dataset): richiesta con il nuovo simbolo", async () => {
  await mount();
  await respond(0, env("M15", 5));
  await rerender({ symbol: "XAUUSD" });
  expect(param(1, "symbol")).toBe("XAUUSD");
});

test("cambio dataset con finestra ANCORATA attiva: l'ancora vecchia non viene mai usata sul nuovo dataset", async () => {
  const { end } = await anchorFar();
  expect(reg().anchored()).toBe(end);
  await respond(5, env("M15", 30, T0, { has_more: false }));
  const nReq = reqs.length;
  await rerender({ source: "SYN-B" });
  await flush();
  expect(reg().anchored()).toBeNull();
  expect(reqs.length).toBeGreaterThan(nReq);
  for (let i = nReq; i < reqs.length; i += 1) { expect(param(i, "source")).toBe("SYN-B"); expect(param(i, "before")).toBeNull(); }
  expect(q("pane-tail-0")).toBeNull();
});

// ------------------------------------------------------------------ errori
describe("gestione degli errori (nessun dato sintetico mostrato)", () => {
  test.each([[403, /non autorizzati/], [401, /Sessione scaduta/], [500, /Errore di rete/]])("HTTP %s", async (status, re) => {
    await mount();
    await fail(0, { response: { status } });
    expect(q("pane-error-0").textContent).toMatch(re);
    expect(lastSetData()).toEqual([]);
  });
  test("errore senza risposta (rete): messaggio generico", async () => {
    await mount();
    await fail(0, new Error("Network Error"));
    expect(q("pane-error-0").textContent).toMatch(/Errore di rete/);
  });
  test("stato diverso da AVAILABLE_*: motivo mostrato e dichiarazione 'nessun dato sintetico'", async () => {
    await mount();
    await respond(0, { status: "NOT_AUTHORIZED", reason: "PARTITION_DENIED", bars: [] });
    expect(q("pane-error-0").textContent).toMatch(/PARTITION_DENIED/);
    expect(q("pane-error-0").textContent).toMatch(/Nessun dato sintetico/);
  });
  test("richiesta annullata (cancel): nessun errore visibile", async () => {
    await mount();
    await fail(0, { code: "ERR_CANCELED" });
    expect(q("pane-error-0")).toBeNull();
    await rerender({ tf: "H1" });
    await fail(1, { name: "CanceledError" });
    expect(q("pane-error-0")).toBeNull();
  });
  test("errore di una richiesta obsoleta non sovrascrive il caricamento corrente", async () => {
    await mount();
    await rerender({ tf: "H1" });
    await respond(1, env("H1", 5));
    await fail(0, { response: { status: 500 } });
    expect(q("pane-error-0")).toBeNull();
    expect(q("pane-strip-0").textContent).toContain("5 barre");
  });
  test("dopo un errore, un nuovo contesto ricarica e pulisce il messaggio", async () => {
    await mount();
    await fail(0, { response: { status: 403 } });
    await rerender({ tf: "H1" });
    expect(q("pane-error-0")).toBeNull();
    await respond(1, env("H1", 3));
    expect(q("pane-strip-0").textContent).toContain("3 barre");
  });
});

// ------------------------------------------------------------------ paginazione all'indietro
describe("paginazione", () => {
  const loadWithMore = async (n = 100) => { await mount(); await respond(0, env("M15", n, T0 + 1000 * 900, { has_more: true, next_before: T0 + 1000 * 900 })); };
  const onLogical = () => last(H.ts.subscribeVisibleLogicalRangeChange)[0];

  test("scorrendo verso il bordo sinistro chiede la pagina precedente (before=next_before, limite 1000) e la antepone", async () => {
    await loadWithMore(100);
    await act(async () => { onLogical()({ from: 3, to: 100 }); });
    expect(reqs).toHaveLength(2);
    expect([param(1, "before"), param(1, "limit")]).toEqual([String(T0 + 1000 * 900), "1000"]);
    await respond(1, env("M15", 40, T0 + 960 * 900, { has_more: false, next_before: null }));
    const d = lastSetData();
    expect(d).toHaveLength(140);
    expect(d[0].time).toBe(T0 + 960 * 900);
    expect(d[40].time).toBe(T0 + 1000 * 900);                                           // continuita': nessun buco, nessun duplicato
    expect(last(H.ts.setVisibleLogicalRange)[0]).toEqual({ from: 3 + 40, to: 100 + 40 });   // la vista resta sulle stesse barre
  });

  test("una sola pagina alla volta: richieste ripetute mentre la prima e' in volo non ne generano altre", async () => {
    await loadWithMore();
    await act(async () => { onLogical()({ from: 2, to: 90 }); onLogical()({ from: 1, to: 89 }); onLogical()({ from: 0, to: 88 }); });
    expect(reqs).toHaveLength(2);
  });

  test("due navigazioni simultanee verso lo stesso evento lontano non generano pagine concorrenti", async () => {
    await loadWithMore();
    const target = { from: T0, to: T0 + 40 * 900 };
    await act(async () => { reg().focusRange(target); reg().focusRange(target); });
    const pages = reqs.filter((r) => /limit=1000/.test(r.url));
    expect(pages).toHaveLength(1);                                                         // una sola PAGINA in volo (la seconda navigazione riancora, non pagina in parallelo)
  });

  test("lontano dal bordo, a inizio dataset (has_more falso) o senza next_before: nessuna richiesta", async () => {
    await loadWithMore();
    await act(async () => { onLogical()({ from: 30, to: 100 }); });
    expect(reqs).toHaveLength(1);
    await act(async () => { onLogical()(null); });
    expect(reqs).toHaveLength(1);
  });
  test("has_more falso: nessuna pagina", async () => {
    await mount(); await respond(0, env("M15", 20, T0, { has_more: false, next_before: null }));
    await act(async () => { last(H.ts.subscribeVisibleLogicalRangeChange)[0]({ from: 0, to: 20 }); });
    expect(reqs).toHaveLength(1);
  });

  test("RISPOSTA OBSOLETA: pagina in volo mentre cambia il timeframe -> non viene anteposta alle barre del nuovo timeframe", async () => {
    await loadWithMore();
    await act(async () => { onLogical()({ from: 3, to: 100 }); });
    await rerender({ tf: "H1" });
    await respond(2, env("H1", 6, T0));
    const h1 = lastSetData();
    await respond(1, env("M15", 40, T0 + 960 * 900, { has_more: false }));                // pagina M15 tardiva
    expect(lastSetData()).toBe(h1);
    expect(h1).toHaveLength(6);
  });

  test("pagina con stato non disponibile: ignorata, il dato gia' caricato resta", async () => {
    await loadWithMore(100);
    await act(async () => { onLogical()({ from: 3, to: 100 }); });
    await respond(1, { status: "NOT_AUTHORIZED", bars: [] });
    expect(lastSetData()).toHaveLength(100);
  });
});

// ------------------------------------------------------------------ navigazione verso eventi lontani
describe("focusRange (eventi lontani)", () => {
  test("destinazione dentro il dato caricato: nessuna richiesta, intervallo applicato ritagliato ai limiti delle barre", async () => {
    await mount(); await respond(0, env("M15", 200));
    const ok = await act(async () => reg().focusRange({ from: T0 + 20 * 900, to: T0 + 60 * 900 }));
    expect(reqs).toHaveLength(1);
    expect(ok).toBe(true);
    expect(last(H.ts.setVisibleRange)[0]).toEqual({ from: T0 + 20 * 900, to: T0 + 60 * 900 });
    await act(async () => reg().focusRange({ from: T0 - 99999, to: T0 + 10 * 900 }));
    expect(last(H.ts.setVisibleRange)[0].from).toBe(T0);                                  // ritagliato alla prima barra
  });

  test("evento prima del dato con has_more: pagina all'indietro fino a 4 volte poi riancora con before = to + 30% della finestra", async () => {
    const { end } = await anchorFar();
    expect(reqs).toHaveLength(6);                                                          // coda + 4 pagine + riancoraggio
    expect([param(5, "before"), param(5, "limit")]).toEqual([String(end), "1500"]);
    expect(reg().anchored()).toBe(end);
    await respond(5, env("M15", 60, T0 - 20 * 900, { has_more: true, next_before: T0 - 20 * 900 }));
    expect(q("pane-strip-0").textContent).toContain("finestra fino a");
    expect(q("pane-tail-0")).not.toBeNull();
    expect(last(H.ts.setVisibleRange)[0]).toEqual({ from: T0, to: T0 + 40 * 900 });         // la vista e' sulla destinazione, non in coda
  });

  test("finestra ancorata gia' attiva e nuovo evento OLTRE la sua fine: nuovo riancoraggio (non si carica tutta la storia)", async () => {
    await anchorFar();
    await respond(5, env("M15", 60, T0 - 20 * 900, { has_more: true, next_before: T0 - 20 * 900 }));
    const nReq = reqs.length;
    const target2 = { from: T0 + 5000 * 900, to: T0 + 5040 * 900 };
    await act(async () => { reg().focusRange(target2); });
    const end2 = Math.round(target2.to + (target2.to - target2.from) * 0.3);
    expect(reqs).toHaveLength(nReq + 1);
    expect(param(nReq, "before")).toBe(String(end2));
    expect(reg().anchored()).toBe(end2);
  });

  test("pagina di richiamo che copre la destinazione: intervallo applicato DOPO il setData (nessun 'vista rimasta in coda')", async () => {
    await mount(); await respond(0, env("M15", 20, T0 + 1000 * 900, { has_more: true, next_before: T0 + 1000 * 900 }));
    const target = { from: T0 + 960 * 900, to: T0 + 990 * 900 };
    let p;
    await act(async () => { p = reg().focusRange(target); });
    await respond(1, env("M15", 60, T0 + 950 * 900, { has_more: true, next_before: T0 + 950 * 900 }));
    await tick(220);
    await act(async () => { await p; });
    expect(lastSetData()).toHaveLength(80);
    expect(last(H.ts.setVisibleRange)[0]).toEqual({ from: target.from, to: target.to });
  });

  test("toTail: annulla la finestra ancorata e ricarica la coda del dataset", async () => {
    await anchorFar();
    await respond(5, env("M15", 60, T0 - 20 * 900, { has_more: true, next_before: T0 - 20 * 900 }));
    const nReq = reqs.length;
    await act(async () => { q("pane-tail-0").click(); });
    expect(reg().anchored()).toBeNull();
    expect(reqs).toHaveLength(nReq + 1);
    expect(param(nReq, "before")).toBeNull();
    expect(q("pane-tail-0")).toBeNull();
  });
});

// ------------------------------------------------------------------ nessun ciclo di propagazione
describe("assenza di echi/cicli di sincronizzazione", () => {
  const visible = () => last(H.ts.subscribeVisibleTimeRangeChange)[0];
  const xh = () => last(H.chart.subscribeCrosshairMove)[0];

  test("un range ricevuto da fuori (setRange) non viene rimbalzato a onRange (finestra di 300 ms); un range dell'utente si'", async () => {
    await mount(); await respond(0, env("M15", 100));
    props.onRange.mockClear();
    await act(async () => { reg().setRange({ from: T0 + 900, to: T0 + 50 * 900 }); });
    visible()({ from: T0 + 900, to: T0 + 50 * 900 });                                      // eco della libreria subito dopo
    expect(props.onRange).not.toHaveBeenCalled();
    now += 301;                                                                             // l'utente trascina
    visible()({ from: T0 + 2 * 900, to: T0 + 51 * 900 });
    expect(props.onRange).toHaveBeenCalledWith("p0", { from: T0 + 2 * 900, to: T0 + 51 * 900 });
  });

  test("durante la paginazione la variazione di range provocata dal caricamento non viene propagata", async () => {
    await mount(); await respond(0, env("M15", 100, T0 + 1000 * 900, { has_more: true, next_before: T0 + 1000 * 900 }));
    props.onRange.mockClear();
    await act(async () => { last(H.ts.subscribeVisibleLogicalRangeChange)[0]({ from: 2, to: 90 }); });
    visible()({ from: T0 + 1000 * 900, to: T0 + 1090 * 900 });
    expect(props.onRange).not.toHaveBeenCalled();
  });

  test("il crosshair impostato da un altro pane non viene rimbalzato (90 ms); il movimento locale si'", async () => {
    await mount(); await respond(0, env("M15", 50));
    props.onCrosshair.mockClear();
    await act(async () => { reg().setCrosshairTime(T0 + 5 * 900 + 100); });
    expect(last(H.chart.setCrosshairPosition)[1]).toBe(T0 + 5 * 900);                      // barra contenente l'istante
    xh()({ time: T0 + 5 * 900 });
    expect(props.onCrosshair).not.toHaveBeenCalled();
    now += 100;
    xh()({ time: T0 + 6 * 900 });
    expect(props.onCrosshair).toHaveBeenCalledWith("p0", T0 + 6 * 900);
    xh()({});                                                                               // uscita dal grafico
    expect(props.onCrosshair).toHaveBeenLastCalledWith("p0", null);
  });

  test("crosshair fuori dalla copertura del pane: viene rimosso, non inventato", async () => {
    await mount(); await respond(0, env("M15", 10));
    await act(async () => { reg().setCrosshairTime(T0 - 5000); });
    expect(H.chart.clearCrosshairPosition).toHaveBeenCalled();
    expect(H.chart.setCrosshairPosition).not.toHaveBeenCalled();
    await act(async () => { reg().setCrosshairTime(null); });
    expect(H.chart.clearCrosshairPosition).toHaveBeenCalledTimes(2);
  });

  test("shiftBy sposta la finestra corrente senza cambiare la larghezza", async () => {
    await mount(); await respond(0, env("M15", 200));
    H.ts.getVisibleRange.mockImplementation(() => ({ from: T0 + 20 * 900, to: T0 + 60 * 900 }));
    await act(async () => reg().shiftBy(-900 * 10));
    expect(last(H.ts.setVisibleRange)[0]).toEqual({ from: T0 + 10 * 900, to: T0 + 50 * 900 });
  });
});

// ------------------------------------------------------------------ controlli e ciclo di vita
test("selettore TF: i timeframe assenti nel dataset sono disabilitati (n/d) e il cambio chiama onTf(index, tf)", async () => {
  await mount({ tfs: ["M15", "H1"] });
  const opts = [...host.querySelectorAll('[data-testid="pane-tf-0"] option')];
  expect(opts.find((o) => o.value === "M1").disabled).toBe(true);
  expect(opts.find((o) => o.value === "M1").textContent).toContain("(n/d)");
  expect(opts.find((o) => o.value === "H1").disabled).toBe(false);
  const sel = q("pane-tf-0");
  await act(async () => { sel.value = "H1"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(props.onTf).toHaveBeenCalledWith(0, "H1");
});

test("simbolo: nascosto se sincronizzato, altrimenti selezionabile; sync per-pane notifica onLinked", async () => {
  await mount({ symbolLocked: true });
  expect(q("pane-symbol-0")).toBeNull();
  await rerender({ symbolLocked: false });
  expect(q("pane-symbol-0")).not.toBeNull();
  const cb = q("pane-linked-0");
  await act(async () => { cb.click(); });
  expect(props.onLinked).toHaveBeenCalledWith(0, false);
});

test("registro imperativo: registrato per paneId, getBars/getMeta riflettono il dato, rimosso allo smontaggio", async () => {
  await mount(); await respond(0, env("M15", 12));
  expect(reg().getBars()).toHaveLength(12);
  expect(reg().getMeta().dataset_id).toBe("SYN-A");
  expect(reg().tf).toBe("M15");
  await act(async () => root.unmount());
  expect(registry.current.p0).toBeUndefined();
  root = createRoot(host);
});

test("cambio tema: il grafico viene ricreato (rimosso e creato di nuovo) senza perdere i dati richiesti", async () => {
  await mount(); await respond(0, env("M15", 12));
  const created = require("lightweight-charts").createChart.mock.calls.length;
  await rerender({ dark: true });
  expect(require("lightweight-charts").createChart.mock.calls.length).toBe(created + 1);
  expect(H.chart.remove).toHaveBeenCalled();
  expect(lastSetData()).toHaveLength(12);                                                // i dati ricaricati nella nuova serie
});

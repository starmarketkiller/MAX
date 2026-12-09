// CHART-MULTISCALE-VERIFY-01 — due ChartPane montati insieme (due timeframe, stesso simbolo): isolamento delle richieste e delle risposte, cambio TF di un pane mentre l'altro e' in volo,
// smontaggio con richiesta in volo. Test AGGIUNTIVI: i test preesistenti di ChartPane non sono toccati. Fixture SINTETICHE (nessun dato di mercato). Non sostituiscono le verifiche nel browser reale.
import React, { act } from "react";
import { createRoot } from "react-dom/client";

jest.mock("lightweight-charts", () => {
  const h = {};
  h.series = { setData: jest.fn() };
  h.ts = { fitContent: jest.fn(), setVisibleLogicalRange: jest.fn(), getVisibleLogicalRange: jest.fn(), setVisibleRange: jest.fn(), getVisibleRange: jest.fn(),
    subscribeVisibleTimeRangeChange: jest.fn(), subscribeVisibleLogicalRangeChange: jest.fn() };
  h.chart = { addSeries: jest.fn(), timeScale: () => h.ts, resize: jest.fn(), remove: jest.fn(), subscribeCrosshairMove: jest.fn(), setCrosshairPosition: jest.fn(), clearCrosshairPosition: jest.fn(), applyOptions: jest.fn(), priceScale: () => ({ applyOptions: jest.fn() }) };
  return { createChart: jest.fn(), CandlestickSeries: {}, __h: h };
});
jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn() } }));
jest.mock("@/components/GeometryLayer", () => ({ __esModule: true, default: () => null }));

import api from "@/lib/api";
import ChartPane from "./ChartPane";
import { T0, bars, envelope, defer } from "@/test/multichart.fixtures";

const H = require("lightweight-charts").__h;
const TFS = ["M1", "M5", "M15", "H1", "H4"];
const STEP = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400 };
let root; let host; let reqs; let registry; let cb;

const flush = async (n = 5) => { for (let i = 0; i < n; i += 1) await act(async () => { await Promise.resolve(); }); };
const strip = (i) => host.querySelector(`[data-testid="pane-strip-${i}"]`).textContent;
const tfOf = (r) => new URL("http://x" + r.url).searchParams.get("tf");
const env = (tf, n) => envelope({ timeframe: tf, bars: bars(n, T0, STEP[tf]) });
const respond = async (r, e) => { await act(async () => { r.resolve(e); }); await flush(); };

function panes(over0 = {}, over1 = {}) {
  const common = { source: "SYN-A", symbol: "GOLD", tfs: TFS, symbols: ["GOLD", "XAUUSD"], symbolLocked: false, onLinked: jest.fn(), dark: false, registry, onRange: jest.fn(), shared: {}, onPick: jest.fn() };
  return (
    <div>
      <ChartPane {...common} paneId="p0" index={0} tf="M15" onTf={cb.onTf0} onCrosshair={cb.onCh0} onLoaded={cb.onLoaded} {...over0} />
      <ChartPane {...common} paneId="p1" index={1} tf="H1" onTf={cb.onTf1} onCrosshair={cb.onCh1} onLoaded={cb.onLoaded} {...over1} />
    </div>
  );
}

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  reqs = []; registry = { current: {} };
  cb = { onTf0: jest.fn(), onTf1: jest.fn(), onCh0: jest.fn(), onCh1: jest.fn(), onLoaded: jest.fn() };
  require("lightweight-charts").createChart.mockImplementation(() => H.chart);
  H.chart.addSeries.mockImplementation(() => H.series);
  H.ts.getVisibleLogicalRange.mockImplementation(() => ({ from: 3, to: 100 }));
  api.get.mockImplementation((url, o) => { const d = defer(); reqs.push({ url, signal: o && o.signal, ...d }); return d.promise.then((data) => ({ data })); });
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); jest.restoreAllMocks(); });

test("due pane visibili: ognuno richiede il PROPRIO timeframe, stesso simbolo/dataset", async () => {
  await act(async () => { root.render(panes()); });
  expect(reqs).toHaveLength(2);
  expect(reqs.map(tfOf).sort()).toEqual(["H1", "M15"]);
  expect(reqs.every((r) => /symbol=GOLD/.test(r.url) && /source=SYN-A/.test(r.url))).toBe(true);
  expect(host.querySelector('[data-testid="pane-strip-0"]')).not.toBeNull();
  expect(host.querySelector('[data-testid="pane-strip-1"]')).not.toBeNull();
});

test("risposte IN ORDINE INVERSO: nessun pane mostra i dati dell'altro timeframe", async () => {
  await act(async () => { root.render(panes()); });
  const rM15 = reqs.find((r) => tfOf(r) === "M15"); const rH1 = reqs.find((r) => tfOf(r) === "H1");
  await respond(rH1, env("H1", 40));                        // H1 arriva per prima
  expect(strip(1)).toContain("40 barre");
  expect(strip(0)).toBe("caricamento…");                    // il pane M15 non e' toccato
  await respond(rM15, env("M15", 120));
  expect(strip(0)).toContain("120 barre");
  expect(strip(1)).toContain("40 barre");                   // e quello H1 non cambia
  const byPane = Object.fromEntries(cb.onLoaded.mock.calls.map(([id, m]) => [id, m]));
  expect(byPane.p0).toEqual(expect.objectContaining({ tf: "M15", n: 120 }));
  expect(byPane.p1).toEqual(expect.objectContaining({ tf: "H1", n: 40 }));
});

test("cambio TF del pane 1 con richiesta in volo: la richiesta del pane 0 NON viene annullata e la sua risposta tardiva e' applicata", async () => {
  await act(async () => { root.render(panes()); });
  const rM15 = reqs.find((r) => tfOf(r) === "M15"); const rH1 = reqs.find((r) => tfOf(r) === "H1");
  await act(async () => { root.render(panes({}, { tf: "M5" })); });                 // il pane 1 passa a M5 mentre H1 e' in volo
  expect(rH1.signal.aborted).toBe(true);                                             // la richiesta H1 e' annullata
  expect(rM15.signal.aborted).toBe(false);                                           // quella del pane 0 no
  const rM5 = reqs.find((r) => tfOf(r) === "M5"); expect(rM5).toBeDefined();
  await respond(rH1, env("H1", 40));                                                  // risposta obsoleta di H1: scartata
  expect(strip(1)).toBe("caricamento…");
  await respond(rM15, env("M15", 90));
  expect(strip(0)).toContain("90 barre");
  await respond(rM5, env("M5", 70));
  expect(strip(1)).toContain("70 barre");
  expect(cb.onLoaded.mock.calls.filter(([id]) => id === "p1").map(([, m]) => m.tf)).toEqual(["M5"]);   // nessun onLoaded per il timeframe precedente
});

test("un errore nel pane 1 non cancella i dati gia' mostrati dal pane 0", async () => {
  await act(async () => { root.render(panes()); });
  const rM15 = reqs.find((r) => tfOf(r) === "M15"); const rH1 = reqs.find((r) => tfOf(r) === "H1");
  await respond(rM15, env("M15", 50));
  await act(async () => { rH1.reject({ response: { status: 500 }, message: "boom" }); }); await flush();
  expect(strip(0)).toContain("50 barre");
  expect(host.textContent).not.toMatch(/undefined|NaN/);
});

test("SMONTAGGIO con richiesta in volo: nessuna eccezione e nessun onLoaded dopo lo smontaggio", async () => {
  await act(async () => { root.render(panes()); });
  const rM15 = reqs.find((r) => tfOf(r) === "M15");
  await act(async () => { root.render(<div />); });                                  // smonta entrambi
  const errs = jest.spyOn(console, "error").mockImplementation(() => {});
  await respond(rM15, env("M15", 30));
  expect(cb.onLoaded).not.toHaveBeenCalled();
  expect(errs.mock.calls.filter(([m]) => /unmounted|Can't perform/.test(String(m)))).toHaveLength(0);
});

test("SMONTAGGIO: le richieste in volo vengono annullate (AbortSignal)", async () => {
  await act(async () => { root.render(panes()); });
  const snapshot = reqs.slice();
  await act(async () => { root.render(<div />); });
  expect(snapshot.every((r) => r.signal.aborted)).toBe(true);
});

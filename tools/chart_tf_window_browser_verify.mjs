// FINAL-FIX-01 — verifica nel browser reale (Edge/CDP): il CAMBIO DI TIMEFRAME conserva la posizione temporale (finestra visibile) del grafico.
// Dati: dataset XM autorizzato (nessun dato sintetico). USO come chart_discovery_paging_verify.mjs:  CHART_MS_ROOT=<cartella> CHART_ORIGIN=http://127.0.0.1:8860 node tools/chart_tf_window_browser_verify.mjs
import { writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { openBrowser, makeReport, sleep } from "./cdp_lib.mjs";

const root = (process.env.CHART_MS_ROOT || process.cwd()).replace(/\\/g, "/");
const origin = process.env.CHART_ORIGIN || "http://127.0.0.1:8860";
const SRC = "XM-GOLD-2026-11-16-20";
const out = resolve(root, "evidence_ms", "screens_tf_window");
const { report, check } = makeReport(origin, { source: SRC });
const fmtUtc = (t) => new Date(t * 1000).toISOString().replace("T", " ").slice(0, 16);
let B;
const range = () => B.ev("JSON.parse(document.querySelector('[data-testid=pane-canvas-0]').parentElement.dataset.range || 'null')");
const last = () => B.ev("Number(document.querySelector('[data-testid=pane-canvas-0]').parentElement.dataset.last || 0)");
const strip = () => B.ev("document.querySelector('[data-testid=pane-strip-0]')?.innerText || ''");
async function setTf(tf) {
  await B.setSelect("pane-tf-0", tf);
  await B.waitFor(`(document.querySelector('[data-testid=pane-strip-0]')?.innerText||'').includes(' ${tf} ') && (document.querySelector('[data-testid=pane-strip-0]')?.innerText||'').includes('barre')`, 160, 250);
  await sleep(1800);
}
try {
  B = await openBrowser({ tag: "tfwin", root, out, origin, report });
  await B.login("chart-geo@local", "chart-geo-local-only");
  await B.cdp("Page.navigate", { url: `${origin}/app/discovery` });
  await B.waitFor("document.querySelectorAll('[data-testid^=pane-strip-]').length>0", 120, 250);
  await B.waitFor("[...document.querySelectorAll('[data-testid^=pane-strip-]')].every(e=>e.innerText.includes('barre'))", 120, 250);
  await sleep(1500);
  await B.clickId("ws-layout-1"); await sleep(400);
  await B.setSelect("ws-source", SRC); await sleep(1200);
  await setTf("M15");
  { const r0 = await range(); report.metrics.push({ initial_view_after_switch_to_M15: r0 && [fmtUtc(r0.from), fmtUtc(r0.to)], n_bars: (await strip()) }); }
  // finestra di PROVA: meta' del dataset XM (infrasettimanale), diversa dalla coda
  const bars = (await B.api(`/chart/ohlc?source=${SRC}&symbol=GOLD&tf=M15&limit=1500`)).bars;
  const mid = bars[Math.floor(bars.length * 0.45)].time;
  await B.setInput("ws-interval-from", fmtUtc(mid - 12 * 3600)); await B.setInput("ws-interval-to", fmtUtc(mid + 12 * 3600));       // finestra esplicita di 24 h (regola di TEST)
  await B.clickId("ws-interval-apply"); await sleep(2500);
  const r15 = await range();
  const tail = await last();
  check("T0 la finestra di prova (24 h) e' lontana dalla coda del dato", r15 && tail - r15.to > 12 * 3600, { range: r15 && [fmtUtc(r15.from), fmtUtc(r15.to)], tail: fmtUtc(tail) });
  await B.shot("T0_m15_finestra.png");
  const near = (a, b, tol) => a && b && Math.abs(a.from - b.from) <= tol && Math.abs(a.to - b.to) <= tol;
  // tolleranza = una barra del timeframe PIU' GROSSO usato (H1): passando da H1 la finestra si allinea al suo bordo e i timeframe successivi la ereditano
  for (const [tf, tol] of [["H1", 3600], ["M5", 3600], ["M15", 3600]]) {
    await setTf(tf);
    const r = await range();
    const t = await last();
    check(`T1 cambio a ${tf}: la finestra temporale visibile e' CONSERVATA (stesso periodo, ±1 barra H1), non la coda`, near(r15, r, tol) && t - r.to > 12 * 3600, { before: r15 && [fmtUtc(r15.from), fmtUtc(r15.to)], after: r && [fmtUtc(r.from), fmtUtc(r.to)], tail: fmtUtc(t) });
    await B.shot(`T1_${tf}_finestra.png`);
  }
  check("T2 nessun errore console", report.console_errors.filter((e) => !/favicon|ResizeObserver/i.test(e)).length === 0, report.console_errors.slice(0, 4));
} catch (e) {
  check("ERRORE SCRIPT", false, String((e && e.stack) || e));
} finally {
  if (B) await B.kill();
  report.summary = { total: report.checks.length, pass: report.checks.filter((c) => c.ok).length, fail: report.checks.filter((c) => !c.ok).length };
  await writeFile(resolve(root, "evidence_ms", "tf_window_report.json"), JSON.stringify(report, null, 1));
  console.log("SUMMARY", JSON.stringify(report.summary));
}

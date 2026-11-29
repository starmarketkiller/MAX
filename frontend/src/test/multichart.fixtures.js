// FINAL-FIX-01 — fixture SINTETICHE e riproducibili per i test del multigrafico: nessun dataset locale, nessun dato di mercato, nessun orologio reale.
// Tutto e' deterministico (formule, nessun random) e dichiarato SINTETICO.
export const T0 = 1_700_000_000;            // 2023-11-14 22:13:20 UTC: valore arbitrario
export const TF_S = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 };

/** n barre contigue, `step` secondi, a partire da `start` (tutte COMPLETE salvo `partialEvery`). Prezzi = formula, non mercato. */
export function bars(n, start = T0, step = 900, partialEvery = 0) {
  return Array.from({ length: n }, (_, i) => ({
    time: start + i * step, open: 1000 + i, high: 1001 + i, low: 999 + i, close: 1000.5 + i, minutes_present: step / 60, minutes_missing: 0,
    completeness: partialEvery && i % partialEvery === 0 ? "PARTIAL" : "COMPLETE", reason: [],
  }));
}

/** Risposta /chart/ohlc nel formato reale (provenienza dichiarata sintetica nel dataset_id). */
export function envelope(over = {}) {
  const b = over.bars || bars(5);
  return {
    status: "AVAILABLE_OFFLINE", source: "REAL_HISTORICAL", dataset_id: "SYN-A", feed_kind: "SYNTHETIC_TEST_FIXTURE", symbol_actual: "GOLD", timeframe: "M15", mode: "HISTORICAL",
    clock_basis: "TERMINAL_CLOCK (synthetic)", calendar_status: "UNVERIFIED", has_more: false, next_before: null, limitations: [], ...over, bars: b,
  };
}

export const SOURCE_A = { dataset_id: "SYN-A", label: "SYN-A", symbol_aliases: ["GOLD", "XAUUSD"], timeframes: ["M1", "M5", "M15", "H1", "H4"], feed_kind: "SYNTHETIC_TEST_FIXTURE" };
export const SOURCE_B = { dataset_id: "SYN-B", label: "SYN-B", symbol_aliases: ["XAUUSD"], timeframes: ["M5", "H1"], feed_kind: "SYNTHETIC_TEST_FIXTURE" };

export function eventCard(over = {}) {
  return {
    event_id: "E1", name: "evento sintetico", dataset_id: "SYN-A", source: "SYNTHETIC_TEST_FIXTURE", symbol: "GOLD", clock_basis: "TERMINAL_CLOCK (synthetic)", timeframe_observation: "H4",
    outcome: "REVERSAL", pivot: { t: T0 + 100 * 14400, price: 1100, kind: "HIGH" }, origin: null, destination: null, discovered_at: T0, author: "u", author_verified: true, imported_by: null,
    revision: 1, status: "ACTIVE", structures: [], geometries: [], annotations: [], hypotheses: [], evidence_for: [], evidence_against: [], analog_links: [],
    classification: "UNCLASSIFIED", size_class: "UNCLASSIFIED", epistemic_mode: "RETROSPECTIVE_DISCOVERY", validation_status: "NOT_VALIDATED", units: { pip_size: 0.1, point: null, tick_size: null },
    derived: { prior_direction: "UP", next_direction: "DOWN", prior_leg: null, next_leg: null }, ...over,
  };
}

/** Promessa controllabile dal test (per ordinare le risposte e provare le risposte obsolete). */
export function defer() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

export const flush = async (act, n = 6) => { for (let i = 0; i < n; i += 1) await act(async () => { await Promise.resolve(); }); };

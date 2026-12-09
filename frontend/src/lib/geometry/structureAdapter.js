// Display adapter only. No recognition, trading decision or data-source authorization.
import { sameInstrument } from "./geometryMath";

export const STRUCTURE_SCHEMA = "nexus.chart.structures.v1-draft";
export const SOURCES = ["TE03", "MGCORE", "MGCORE_SWING"];
export const COLORS = { TE03: "#0284c7", MGCORE: "#a855f7", MGCORE_SWING: "#d97706", MANUAL: "#16a34a" };
const FAMILIES = new Set(["HORIZONTAL_CLOSE_PAIR", "HORIZONTAL_SPIKE_PAIR_UP", "HORIZONTAL_SPIKE_PAIR_LOW",
  "HORIZONTAL_BODY_PAIR_UP", "HORIZONTAL_BODY_PAIR_LOW", "TE_LEVEL_WICK", "TE_LEVEL_BODY", "TE_LEVEL_WICK_BODY", "TE_DIAGONAL_WICK",
  "DIAGONAL_UPPER_SPIKE", "DIAGONAL_LOWER_SPIKE", "DIAGONAL_BODY", "ZONE_PIVOT1_PIVOT2"]);
const STATES = new Set(["CANDIDATE_UNVALIDATED", "ACTIVE", "TESTED", "BROKEN", "INVALIDATED", "SUPERSEDED", "ARCHIVED"]);
const fail = (code) => { throw new Error(code); };
const obj = (v) => v && typeof v === "object" && !Array.isArray(v);
const num = (v) => typeof v === "number" && Number.isFinite(v);
const text = (v) => typeof v === "string" && v.length > 0 && v.length <= 2048;
const time = (v) => num(v) && Number.isSafeInteger(v) && v >= 0;
const strings = (v) => Array.isArray(v) && v.length <= 100 && v.every(text);

/** Wrapper carries dataset identity and clock explicitly; never guess ms/s or broker->UTC. */
export function readStructureExport(doc, context, { computed = false } = {}) {
  if (!obj(doc) || doc.schema !== STRUCTURE_SCHEMA || !SOURCES.includes(doc.source)
    || !["ms", "s"].includes(doc.time_unit) || !Array.isArray(doc.records) || doc.records.length > 5000) fail("INVALID_EXPORT");
  if (!text(doc.dataset_id) || !text(doc.dataset_version) || !text(doc.clock_basis) || !text(doc.symbol)
    || doc.dataset_id !== context.dataset_id || doc.dataset_version !== context.dataset_version
    || doc.clock_basis !== context.clock_basis || !sameInstrument(doc.symbol, context.symbol)) fail("DATASET_OR_CLOCK_MISMATCH");
  if (!["SYNTHETIC", "RETROSPECTIVE_DISCOVERY"].includes(doc.epistemic_mode)) fail("UNSUPPORTED_EPISTEMIC_MODE");
  if (!/^[a-f0-9]{64}$/.test(doc.producer_artifact_sha256 || "")) fail("MISSING_PROVENANCE_HASH");
  const scale = doc.time_unit === "ms" ? 1000 : 1;
  const ids = new Set();
  // Validate ALL records before publishing ANY projection (including future/unsupported records).
  const records = doc.records.map((r) => {
    if (!obj(r) || !text(r.id) || ids.has(r.id)) fail("INVALID_OR_DUPLICATE_ID");
    ids.add(r.id);
    if (r.record_type !== "STRUCTURE" || r.source !== doc.source || !text(r.engine_version) || !text(r.type)
      || !obj(r.provenance) || !text(r.provenance.definition_basis) || !strings(r.open_definitions)
      || !time(r.available_at) || !time(r.valid_from) || !STATES.has(r.status)
      || !num(r.timeframe_ms) || r.timeframe_ms <= 0 || !Array.isArray(r.anchor_points)
      || r.anchor_points.length !== (r.source === "TE03" && r.type.startsWith("TE_LEVEL_") ? 1 : 2)) fail("INVALID_STRUCTURE");
    if (!Array.isArray(r.validations) || r.validations.length || !Array.isArray(r.invalidations) || r.invalidations.length) fail("LIFECYCLE_REQUIRES_VERSIONED_HISTORY");
    if (r.confirmation !== undefined && r.confirmation !== "NOT_VALIDATED") fail("VALIDATION_PROMOTION_DENIED");
    const anchors = r.anchor_points.map((a) => {
      if (!obj(a) || !text(a.origin) || !time(a.t_extreme) || !time(a.t_available) || !num(a.price)
        || a.t_extreme > a.t_available || a.t_available > r.available_at) fail("UNCONFIRMED_ANCHOR");
      if (a.bar_open !== null && a.bar_open !== undefined && (!time(a.bar_open) || a.bar_open > a.t_extreme)) fail("INVALID_BAR_ORIGIN");
      return { t: a.t_extreme / scale, price: a.price, available_at: a.t_available / scale, origin: a.origin,
        bar_open: a.bar_open == null ? null : a.bar_open / scale };
    });
    let history = [];
    if (r.status_history !== undefined) {
      if (!Array.isArray(r.status_history) || r.status_history.length > 1000) fail("INVALID_HISTORY");
      let prev = r.available_at;
      history = r.status_history.map((h) => {
        if (!obj(h) || !time(h.available_at) || h.available_at <= prev || !STATES.has(h.status)) fail("INVALID_HISTORY");
        prev = h.available_at;
        return { available_at: h.available_at / scale, status: h.status };
      });
    }
    if (!obj(r.geometry)) fail("INVALID_GEOMETRY");
    const g = r.geometry;
    let shape;
    if ((r.type.startsWith("DIAGONAL_") || r.type === "TE_DIAGONAL_WICK") && FAMILIES.has(r.type)) {
      if (![g.t1, g.t2].every(time) || ![g.p1, g.p2, g.slope_per_ms].every(num) || g.t2 <= g.t1
        || g.t1 / scale !== anchors[0].t || g.t2 / scale !== anchors[1].t
        || g.p1 !== anchors[0].price || g.p2 !== anchors[1].price
        || Math.abs(g.slope_per_ms * (g.t2 - g.t1) * (scale === 1 ? 1000 : 1) - (g.p2 - g.p1)) > 1e-7) fail("INCONSISTENT_DIAGONAL");
      shape = { type: "ray", anchors: anchors.map((a) => ({ t: a.t, price: a.price })) };
    } else if (FAMILIES.has(r.type)) {
      if (!num(g.band_lo) || !num(g.band_hi) || g.band_lo > g.band_hi
        || anchors.some((a) => a.price < g.band_lo || a.price > g.band_hi)) fail("INVALID_BAND");
      if (g.mid_marker !== undefined && (!num(g.mid_marker) || g.mid_marker !== (g.band_lo + g.band_hi) / 2)) fail("INVALID_MID_MARKER");
      shape = { type: "price_band", anchors: [{ t: anchors[0].t, price: g.band_lo }, { t: anchors.at(-1).t, price: g.band_hi }], mid: g.mid_marker };
    }
    return { id: r.id, source: doc.source, type: r.type, version: r.engine_version, timeframe_ms: r.timeframe_ms,
      available_at: r.available_at / scale, valid_from: r.valid_from / scale,
      origin_at: Math.min(...anchors.map((a) => a.t)), anchors, shape, initial_status: r.status, history,
      definition: r.provenance.definition_basis, open_definitions: [...r.open_definitions],
      dataset_id: doc.dataset_id, dataset_version: doc.dataset_version, clock_basis: doc.clock_basis,
      declared_artifact_sha256: doc.producer_artifact_sha256,
      output_kind: computed ? "COMPUTED_PRODUCER" : "IMPORTED",
      producer_provenance: doc.producer_provenance || null,
      why: typeof r.why === "string" ? r.why : r.provenance.definition_basis,
      definition_state: r.definition_state || "UNVERIFIED_LEGACY_IMPORT", confirmation: r.confirmation || "NOT_VALIDATED",
      experimental: r.experimental === true, native_state: r.native_state || null,
      od_registry: r.od_registry || null, params_hash: r.params_hash || null,
      lifecycle_origin: r.lifecycle_origin || "PRODUCER_OR_IMPORT_DECLARATION",
      family: r.overlay || (r.type.includes("DIAGONAL") ? r.type.includes("BODY") ? "D_BODY" : "D_WICK" : r.type.includes("BODY") ? "H_BODY" : r.type.includes("CLOSE") ? "H_CLOSE" : r.type.startsWith("ZONE") ? "Z_P1P2" : "H_WICK"),
      epistemic_mode: doc.epistemic_mode, badge: "CANDIDATE_UNVERIFIED" };
  });
  return { source: doc.source, records, dataset_id: doc.dataset_id, dataset_version: doc.dataset_version, clock_basis: doc.clock_basis };
}

export function structuresAt(batch, cutoff, context) {
  if (!num(cutoff) || cutoff < 0 || !batch) return [];
  if (batch.dataset_id !== context.dataset_id || batch.dataset_version !== context.dataset_version || batch.clock_basis !== context.clock_basis) return [];
  return batch.records.filter((r) => r.available_at <= cutoff && r.anchors.every((a) => a.available_at <= cutoff)).map((r) => {
    // Future lifecycle events and raw source objects are never passed to inspection.
    const known = r.history.filter((h) => h.available_at <= cutoff);
    const { history, initial_status, ...safe } = r;
    const irreversible = ["INVALIDATED", "ARCHIVED", "SUPERSEDED"].includes(initial_status) ? initial_status
      : known.find((h) => ["INVALIDATED", "ARCHIVED", "SUPERSEDED"].includes(h.status))?.status;
    const status = irreversible || (known.length ? known[known.length - 1].status : initial_status);
    return { ...safe, status,
      eligible_from: r.valid_from, usable_at_cutoff: r.valid_from <= cutoff && !["INVALIDATED", "ARCHIVED", "SUPERSEDED", "BROKEN"].includes(status),
      decision_authorization: "SIMULATED_RESEARCH_ONLY_NOT_TRADING",
      invalidated_at: known.filter((h) => h.status === "INVALIDATED").at(-1)?.available_at ?? null };
  });
}

export function renderGeometry(row) {
  if (!row.shape) return null;
  return { ...row.shape, geometry_id: `${row.source}:${row.id}`, clock_basis: row.clock_basis,
    style: { color: COLORS[row.source], extend: "right", dash: row.source === "TE03" ? "dashed" : "solid" } };
}

/** Explicit pair selection only: deltas are descriptions, NOT matching thresholds or predictive evidence. */
export function compareStructures(a, b, at) {
  if (!a || !b || a.source === b.source || a.dataset_id !== b.dataset_id || a.dataset_version !== b.dataset_version || a.clock_basis !== b.clock_basis) return { status: "NOT_COMPARABLE" };
  const slope = (r) => r.anchors.length === 2 && r.anchors[1].t !== r.anchors[0].t
    ? (r.anchors[1].price - r.anchors[0].price) / (r.anchors[1].t - r.anchors[0].t) : 0;
  const project = (r) => r.anchors[0].price + slope(r) * (at - r.anchors[0].t);
  return { status: [...a.open_definitions, ...b.open_definitions].length ? "OPEN_DEFINITION_DIFFERENCE" : "DESCRIPTIVE_ONLY",
    type_equal: a.type === b.type, anchor_count_equal: a.anchors.length === b.anchors.length,
    anchor_price_deltas: a.anchors.length === b.anchors.length ? a.anchors.map((x, i) => x.price - b.anchors[i].price) : null,
    anchor_time_deltas_seconds: a.anchors.length === b.anchors.length ? a.anchors.map((x, i) => x.t - b.anchors[i].t) : null,
    slope_delta_price_per_second: a.shape?.type === "ray" && b.shape?.type === "ray" ? slope(a) - slope(b) : null,
    projection_delta_price: a.shape?.type === "ray" && b.shape?.type === "ray" && num(at) ? project(a) - project(b) : null,
    reference_price_delta_price: a.shape?.type !== "ray" && b.shape?.type !== "ray"
      ? a.anchors.reduce((n, x) => n + x.price, 0) / a.anchors.length - b.anchors.reduce((n, x) => n + x.price, 0) / b.anchors.length : null,
    availability_delta_seconds: num(a.available_at) && num(b.available_at) ? a.available_at - b.available_at : null, predictive_value: "NOT_EVALUATED" };
}

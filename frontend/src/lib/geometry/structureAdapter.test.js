import fixture from "./fixtures/mgcore_synthetic.json";
import connected from "./fixtures/connected_synthetic_sample.json";
import { readStructureExport, structuresAt, renderGeometry, compareStructures } from "./structureAdapter";
import { buildScene } from "./geometryMath";

const clone = (x) => JSON.parse(JSON.stringify(x));
const context = { dataset_id: fixture.dataset_id, dataset_version: fixture.dataset_version, clock_basis: "UTC", symbol: "GOLD" };
const doc = () => clone(fixture);
const load = (d = doc()) => readStructureExport(d, context);
const end = Math.max(...fixture.records.map((r) => r.available_at / 1000)) + 100000;

test("real mgcore producer on SYNTHETIC bars: all seven exported families adapt without recognition in Chart", () => {
  const b = load(); expect(b.records).toHaveLength(7);
  expect(new Set(b.records.map((r) => r.type)).size).toBe(7);
  expect(structuresAt(b, end, context).every((r) => r.badge === "CANDIDATE_UNVERIFIED")).toBe(true);
});

test.each([
  ["schema", (d) => { d.schema = "v0"; }],
  ["source", (d) => { d.source = "MANUAL"; }],
  ["dataset", (d) => { d.dataset_id = "other"; }],
  ["fingerprint", (d) => { d.dataset_version = "old"; }],
  ["clock", (d) => { d.clock_basis = "TERMINAL_UNVERIFIED"; }],
  ["symbol", (d) => { d.symbol = "EURUSD"; }],
  ["unit", (d) => { delete d.time_unit; }],
  ["missing provenance", (d) => { delete d.producer_artifact_sha256; }],
  ["predictive promotion", (d) => { d.epistemic_mode = "VALIDATED"; }],
  ["duplicate", (d) => { d.records.push(clone(d.records[0])); }],
  ["future duplicate", (d) => { const r = clone(d.records[0]); r.available_at += 999999999; d.records.push(r); }],
  ["missing time", (d) => { delete d.records[0].available_at; }],
  ["boolean time", (d) => { d.records[0].available_at = true; }],
  ["unconfirmed anchor", (d) => { d.records[0].anchor_points[0].t_available = d.records[0].available_at + 1; }],
  ["anchor in future", (d) => { d.records[0].anchor_points[0].t_extreme = d.records[0].anchor_points[0].t_available + 1; }],
  ["missing definition", (d) => { d.records[0].provenance = {}; }],
  ["malformed definition list", (d) => { d.records[0].open_definitions = []; d.records[0].open_definitions.push({}); }],
  ["partial band", (d) => { d.records[0].geometry.band_lo = "3000"; }],
  ["old lifecycle shape", (d) => { d.records[0].invalidations = [{ invalidated_at: 7 }]; }],
  ["ambiguous history", (d) => { d.records[0].status_history = [{ available_at: d.records[0].available_at, status: "INVALIDATED" }]; }],
])("malformed %s refuses entire batch", (_, change) => {
  const d = doc(); change(d); expect(() => load(d)).toThrow();
});

test("partial valid + malformed record never publishes partial rows", () => {
  const d = doc(); d.records.push({ id: "bad" }); let projection = [];
  try { projection = structuresAt(load(d), end, context); } catch { projection = []; }
  expect(projection).toEqual([]);
});

test("availability boundary and both anchor confirmations; visual origin may precede availability", () => {
  const d = doc(); d.records = [d.records[0]]; const b = load(d), r = b.records[0];
  expect(r.origin_at).toBeLessThan(r.available_at);
  expect(structuresAt(b, r.available_at - 0.001, context)).toEqual([]);
  expect(structuresAt(b, r.available_at, context)).toHaveLength(1);
  expect(structuresAt(b, r.available_at, context)[0].usable_at_cutoff).toBe(false);
});

test.each([-1, 0, 1])("valid_from relation %s is producer policy, not an invented universal inequality", (delta) => {
  const d = doc(); d.records[0].valid_from = d.records[0].available_at + delta;
  expect(() => load(d)).not.toThrow();
});

test("prefix invariance and later invalidation: past snapshot and decision input remain byte identical", () => {
  const d = doc(); d.records = [d.records[0]];
  const T = d.records[0].available_at / 1000;
  const before = JSON.stringify(structuresAt(load(d), T, context));
  d.records[0].status_history = [{ available_at: (T + 10) * 1000, status: "INVALIDATED" }];
  const future = clone(doc().records[1]); future.available_at = (T + 10000) * 1000; d.records.push(future);
  expect(JSON.stringify(structuresAt(load(d), T, context))).toBe(before);
  expect(structuresAt(load(d), T + 10, context)[0].status).toBe("INVALIDATED");
  expect(before).not.toContain('"history"'); expect(before).not.toContain("INVALIDATED");
});

test("dataset refresh or unknown cutoff cannot reuse any previous projection", () => {
  const b = load();
  expect(structuresAt(b, end, { ...context, dataset_version: "changed" })).toEqual([]);
  expect(structuresAt(b, null, context)).toEqual([]);
  expect(structuresAt(b, NaN, context)).toEqual([]);
});

test("TE03 envelope is distinct; same source cannot masquerade as other recognizer", () => {
  const d = doc(); d.source = "TE03";
  expect(() => load(d)).toThrow();
  d.records.forEach((r) => { r.source = "TE03"; });
  expect(load(d).source).toBe("TE03"); // contract fixture only, NOT output from TE03 engine
});

test("unknown family stays explicit and undrawn, never converted into a guessed geometry", () => {
  const d = doc(); d.records[0].type = "BUY_TO_SELL_NOT_IMPLEMENTED";
  const r = structuresAt(load(d), end, context)[0]; expect(renderGeometry(r)).toBeNull();
  expect(r.type).toBe("BUY_TO_SELL_NOT_IMPLEMENTED");
});

test("diagonal slope consistency and distinct body/spike family", () => {
  const d = doc(); const r = d.records.find((x) => x.type === "DIAGONAL_BODY");
  r.geometry.slope_per_ms += 1; expect(() => load(d)).toThrow("INCONSISTENT_DIAGONAL");
});

test("same data coordinates project across timeframe changes without mutating anchors", () => {
  const r = structuresAt(load(), end, context).find((x) => x.type === "DIAGONAL_BODY");
  const geom = renderGeometry(r), saved = JSON.stringify(r);
  const a = r.anchors[0].t, b = r.anchors[1].t;
  for (const tfSec of [60, 300, 900, 1800, 3600, 14400, 86400, 604800, 2592000]) {
    expect(buildScene(geom, { bars: [{ time: a }, { time: b }], tfSec, xOf: (i) => i * 100, yOf: (p) => p, width: 800, height: 8000 }).prims.length).toBeGreaterThan(0);
    expect(JSON.stringify(r)).toBe(saved);
  }
});

test("explicit comparison preserves open definitions; no disagreement promoted to error or predictive value", () => {
  const a = structuresAt(load(), end, context)[0], b = { ...a, source: "TE03" };
  const result = compareStructures(a, b, end);
  expect(result.status).toBe("OPEN_DEFINITION_DIFFERENCE");
  expect(result.predictive_value).toBe("NOT_EVALUATED");
  expect(compareStructures(a, a, end).status).toBe("NOT_COMPARABLE");
});

test("VEGETA: invalidated remains historically visible but is never usable at cutoff", () => {
  const d = doc(); d.records = [d.records[0]];
  const r = d.records[0], invalidated = r.valid_from + 1000;
  r.status_history = [{ available_at: invalidated, status: "INVALIDATED" }];
  const b = load(d);
  expect(structuresAt(b, (invalidated - 1) / 1000, context)[0].usable_at_cutoff).toBe(true);
  const historical = structuresAt(b, invalidated / 1000, context);
  expect(historical).toHaveLength(1);
  expect(historical[0].status).toBe("INVALIDATED");
  expect(historical[0].usable_at_cutoff).toBe(false);
});

test.each(["INVALIDATED", "ARCHIVED", "SUPERSEDED", "BROKEN"])("terminal %s is not temporally usable", (status) => {
  const d=doc();d.records=[d.records[0]];d.records[0].status=status;
  expect(structuresAt(load(d),end,context)[0].usable_at_cutoff).toBe(false);
});

test("later ACTIVE does not resurrect a cumulative invalidation", () => {
  const d=doc();d.records=[d.records[0]];const at=d.records[0].valid_from+1000;
  d.records[0].status_history=[{available_at:at,status:"INVALIDATED"},{available_at:at+1000,status:"ACTIVE"}];
  const r=structuresAt(load(d),(at+2000)/1000,context)[0];
  expect(r.status).toBe("INVALIDATED");expect(r.usable_at_cutoff).toBe(false);
});

test("actual computed producer sample adapts native single-anchor TE03 without fabricated anchors", () => {
  for(const d of connected.batches){
    const ctx={dataset_id:d.dataset_id,dataset_version:d.dataset_version,clock_basis:d.clock_basis,symbol:d.symbol};
    const rows=structuresAt(readStructureExport(d,ctx,{computed:true}),connected.state.cutoff,ctx);
    expect(rows.length).toBe(d.records.length);
    expect(rows.every(r=>r.output_kind==="COMPUTED_PRODUCER")).toBe(true);
    if(d.source==="TE03")expect(rows.filter(r=>r.type.startsWith("TE_LEVEL_")).every(r=>r.anchors.length===1)).toBe(true);
  }
});

test("import cannot claim to be computed or validated", () => {
 const d=doc();d.output_kind="COMPUTED_PRODUCER";
 expect(structuresAt(load(d),end,context)[0].output_kind).toBe("IMPORTED");
 d.records[0].confirmation="VALIDATED";expect(()=>load(d)).toThrow("VALIDATION_PROMOTION_DENIED");
});
test("manual single-anchor horizontal compares in price units without inventing causal availability",()=>{
 const a=structuresAt(load(),end,context)[0];
 const manual={...a,source:"MANUAL",anchors:[{t:a.anchors[0].t,price:3000}],available_at:null,shape:{type:"hline"},open_definitions:["MANUAL_CAUSAL_AVAILABILITY_NOT_ATTESTED"]};
 const r=compareStructures(manual,a,end);expect(r.anchor_count_equal).toBe(false);expect(r.anchor_price_deltas).toBeNull();
 expect(typeof r.reference_price_delta_price).toBe("number");expect(r.availability_delta_seconds).toBeNull();expect(r.status).toBe("OPEN_DEFINITION_DIFFERENCE");
});

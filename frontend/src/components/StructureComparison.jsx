import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import api from "@/lib/api";
import GeometryLayer from "./GeometryLayer";
import { buildScene, linearTimeAxis, project, TF_SECONDS } from "@/lib/geometry/geometryMath";
import { COLORS, SOURCES, readStructureExport, structuresAt, renderGeometry, compareStructures } from "@/lib/geometry/structureAdapter";

/** Read-only projection on the EXISTING chart using its time/price transforms. */
export function StructureOverlay({ chartRef, seriesRef, bars, tf, rows, onSelect, epoch, cutoff = null }) {
  const host = useRef(null);
  const clipId = useId().replace(/:/g, "");
  const [scene, setScene] = useState([]);
  const currentRows = new Set(rows);
  useEffect(() => {
    let raf, previous = "", active = true;
    const draw = () => {
      if (!active) return;
      const chart = chartRef.current, series = seriesRef.current, el = host.current;
      let next = [];
      if (chart && series && el && bars.length) {
        try {
          const ts = chart.timeScale();
          const axis = linearTimeAxis(ts.logicalToCoordinate(0), ts.logicalToCoordinate(1));
          if (axis) {
            const ctx = { bars, tfSec: TF_SECONDS[tf], width: ts.width(), height: chart.paneSize?.(0)?.height || el.clientHeight,
              xOf: axis.xOf, yOf: (p) => series.priceToCoordinate(p) };
            if (Number.isFinite(cutoff)) {
              const edge = project({ t: cutoff, price: bars.at(-1).close ?? rows[0]?.anchors[0]?.price }, ctx);
              ctx.width = edge ? Math.max(0, Math.min(ctx.width, edge.x)) : 0;
            }
            next = rows.flatMap((r) => {
              const geometry = renderGeometry(r);
              if (!geometry) return [];
              const projected = buildScene(geometry, ctx);
              if (Number.isFinite(geometry.mid)) {
                projected.prims.push(...buildScene({ type: "hline", anchors: [{ t: r.origin_at, price: geometry.mid }] }, ctx).prims);
              }
              return [{ row: r, ...projected, clipWidth: ctx.width, clipHeight: ctx.height }];
            });
          }
        } catch { next = []; } // chart disposal or transform unavailable: clear the projection
      }
      const signature = JSON.stringify(next);
      if (signature !== previous) { previous = signature; setScene(next); }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => { active = false; cancelAnimationFrame(raf); };
  }, [chartRef, seriesRef, bars, tf, rows, epoch, cutoff]);
  return <svg ref={host} className="absolute inset-0 w-full h-full pointer-events-none z-10" aria-label="Overlay riconoscitori" data-testid="structure-overlay">
    <defs><clipPath id={clipId}><rect width={scene[0]?.clipWidth || 0} height={scene[0]?.clipHeight || 0} /></clipPath></defs>
    {scene.filter(({ row }) => currentRows.has(row)).map(({ row, prims, handles }) => <g key={`${row.source}:${row.id}`} data-structure-id={`${row.source}:${row.id}`} clipPath={`url(#${clipId})`} data-geo-ui="true" style={{ pointerEvents: "visibleStroke", cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); onSelect(`${row.source}:${row.id}`); }} opacity={["INVALIDATED", "ARCHIVED", "SUPERSEDED", "BROKEN"].includes(row.status) ? 0.3 : 1}>
      {prims.map((p, i) => p.kind === "line"
        ? <line key={i} x1={p.x1} y1={p.y1} x2={p.x2} y2={p.y2} stroke={COLORS[row.source]} strokeWidth="2" strokeDasharray={row.experimental || row.type === "DIAGONAL_BODY" ? "3 3" : row.source === "TE03" ? "8 4" : undefined} />
        : p.kind === "rect" ? <rect key={i} x={p.x} y={p.y} width={p.w} height={p.h} fill={COLORS[row.source]} fillOpacity="0.08" stroke={COLORS[row.source]} /> : null)}
      {handles.map((h) => <circle key={h.i} cx={h.x} cy={h.y} r="5" fill={COLORS[row.source]}><title>{row.source}: {row.type} · {row.anchors[h.i]?.origin}</title></circle>)}
      {handles[0] && <text x={handles[0].x + 7} y={handles[0].y - 7} fontSize="10" fill={COLORS[row.source]}>{row.source} · {row.type}{row.experimental ? " EXP" : ""}</text>}
    </g>)}
  </svg>;
}

const btn = "border rounded px-2 py-1 text-xs bg-card";

/** Import-only draft bridge. No new endpoint/feed, no sample data loaded in the product. */
export default function StructureComparison(props) {
  // Parent keys this component by dataset+symbol+version; pending file reads cannot survive identity changes.
  const { meta, symbol, bars, source } = props;
  const context = useMemo(() => ({ dataset_id: meta?.dataset_id, dataset_version: meta?.dataset_version,
    clock_basis: meta?.clock_basis, symbol }), [meta?.dataset_id, meta?.dataset_version, meta?.clock_basis, symbol]);
  const [batches, setBatches] = useState({});
  const [visible, setVisible] = useState({ MANUAL: true, TE03: true, MGCORE: true, MGCORE_SWING: true });
  const [families, setFamilies] = useState({});
  const [manualRows, setManualRows] = useState([]);
  const [message, setMessage] = useState("");
  const [cutoffInput, setCutoffInput] = useState("");
  const [selected, setSelected] = useState(null);
  const [pair, setPair] = useState(["", ""]);
  const generation = useRef(0), mounted = useRef(true), controller = useRef(null);
  const latestTf = useRef(props.tf); latestTf.current = props.tf;
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; generation.current += 1; controller.current?.abort(); }; }, []);
  useEffect(() => {
    if (!meta?.recognizer_lab) return;
    generation.current += 1; controller.current?.abort(); setBatches({}); setSelected(null);
  }, [props.tf, meta?.recognizer_lab]);
  // Connected replay always uses server cutoff, never a caller-controlled overlay timestamp.
  const cutoff = meta?.recognizer_lab ? meta.cutoff : cutoffInput === "" ? null : Number(cutoffInput);
  const allRows = useMemo(() => SOURCES.flatMap((s) => structuresAt(batches[s], cutoff, context)), [batches, cutoff, context]);
  const rows = useMemo(() => allRows.filter((r) => visible[r.source] && families[r.family] !== false), [allRows, visible, families]);
  const pool = [...rows, ...(visible.MANUAL && meta?.lab_mode !== "REPLAY" ? manualRows : [])];
  const picked = pool.find((r) => `${r.source}:${r.id}` === selected);
  const comparison = compareStructures(pool.find((r) => `${r.source}:${r.id}` === pair[0]), pool.find((r) => `${r.source}:${r.id}` === pair[1]), cutoff);
  const ready = !!context.dataset_id && !!context.dataset_version && !!context.clock_basis && context.dataset_id === source && bars.length > 0;
  const manualSnapshot = useCallback((geoms) => {
    setManualRows(geoms.filter((g) => g.dataset_id === context.dataset_id && g.clock_basis === context.clock_basis && g.status === "ACTIVE").map((g) => ({
      id: g.geometry_id, source: "MANUAL", type: g.semantic?.class && g.semantic.class !== "NONE" ? g.semantic.class : g.type, version: g.revision,
      anchors: g.anchors, shape: { type: ["trendline", "ray", "extended_line"].includes(g.type) ? "ray" : g.type },
      dataset_id: g.dataset_id, dataset_version: context.dataset_version, clock_basis: g.clock_basis,
      open_definitions: ["MANUAL_CAUSAL_AVAILABILITY_NOT_ATTESTED"], available_at: null, definition: g.name || g.description || "Annotazione manuale",
      output_kind: "MANUAL_ANNOTATION_NOT_RECOGNIZER" })));
  }, [context]);
  async function calculate() {
    const requestedTf = props.tf;
    const g = ++generation.current;
    controller.current?.abort(); controller.current = new AbortController();
    setBatches({}); setSelected(null); setMessage("Calcolo produttori sul prefisso autorizzato…");
    try {
      const { data } = await api.get(`/chart/lab/recognize?tf=${props.tf}`, { signal: controller.current.signal });
      if (!mounted.current || generation.current !== g || latestTf.current !== requestedTf) return;
      if (data.state.generation !== meta.snapshot_generation || data.state.cutoff !== meta.cutoff) throw new Error("STALE_PRODUCER_RESPONSE");
      const validated = data.batches.map((d) => readStructureExport(d, context, { computed: true }));
      if (new Set(validated.map((b) => b.source)).size !== validated.length) throw new Error("DUPLICATE_BATCH_SOURCE");
      setBatches(Object.fromEntries(validated.map((b) => [b.source, b])));
      setMessage("COMPUTED_PRODUCER · stessi input · SYNTHETIC · NOT_VALIDATED");
    } catch (error) {
      if (!mounted.current || generation.current !== g) return;
      setBatches({}); setMessage("UNAVAILABLE — produttore, limite risorse o contesto non verificato; nessun filtro nascosto");
    }
  }
  async function importFile(e) {
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    const g = ++generation.current;
    // Hide the previous batch immediately, including when a replacement is invalid.
    setBatches({}); setSelected(null); setPair(["", ""]); setMessage("Validazione export…");
    try {
      if (!ready || file.size > 2 * 1024 * 1024) throw new Error("EXPORT_OR_CONTEXT_UNAVAILABLE");
      const raw = JSON.parse(await file.text());
      const batch = readStructureExport(raw, context);
      if (!mounted.current || generation.current !== g) return;
      setBatches({ [batch.source]: batch }); setMessage(`${batch.source}: ${batch.records.length} record importati; proposta non approvata`);
    } catch (error) {
      if (!mounted.current || generation.current !== g) return;
      setBatches({}); setMessage("UNAVAILABLE — export rifiutato; verificare schema, dataset, orologio e ancoraggi.");
    }
  }
  // Add a second source without letting a failed replacement preserve stale structures.
  async function importSecond(e) {
    const retained = batches;
    const file = e.target.files?.[0]; e.target.value = "";
    if (!file) return;
    const g = ++generation.current;
    setBatches({}); setSelected(null); setMessage("Validazione confronto…");
    try {
      if (!ready || file.size > 2 * 1024 * 1024) throw new Error("EXPORT_OR_CONTEXT_UNAVAILABLE");
      const batch = readStructureExport(JSON.parse(await file.text()), context);
      if (!mounted.current || generation.current !== g) return;
      setBatches({ ...retained, [batch.source]: batch }); setMessage("Confronto importato: descrittivo, nessuna validazione predittiva");
    } catch {
      if (mounted.current && generation.current === g) { setBatches({}); setMessage("UNAVAILABLE — intero confronto invalidato"); }
    }
  }
  return <>
    {visible.MANUAL && meta?.lab_mode !== "REPLAY" && <GeometryLayer {...props} onManualSnapshot={manualSnapshot} />}
    <StructureOverlay {...props} rows={ready ? rows : []} cutoff={cutoff} onSelect={setSelected} />
    <details className="absolute top-12 right-2 z-30 bg-card/95 border rounded p-2 max-w-[min(94vw,480px)] max-h-[75%] overflow-auto" data-testid="structure-comparison" onClick={(e) => e.stopPropagation()}>
      <summary className="text-xs cursor-pointer">Confronto geometrico · export locale</summary>
      <p className="text-xs">MANUAL / TE-03 / mgcore. CANDIDATE_UNVERIFIED. Nessun segnale operativo.</p>
      {meta?.recognizer_lab && <button className={btn} data-testid="recognizer-calculate" disabled={!ready} onClick={calculate}>Calcola TE-03 / mgcore default / swing_only sul prefisso</button>}
      <div className="flex gap-2 my-2">{["MANUAL", ...SOURCES].map((s) => <label key={s} className="text-xs"><input type="checkbox" aria-label={`Mostra ${s}`} checked={visible[s]} onChange={(e) => setVisible((v) => ({ ...v, [s]: e.target.checked }))} /> {s}</label>)}</div>
      <p className="text-xs">TE-03: {batches.TE03 ? "EXPORT_LOCALE" : "NON_DISPONIBILE"} · mgcore: {batches.MGCORE ? "EXPORT_LOCALE" : "NON_DISPONIBILE"}</p>
      <p className="text-xs">mgcore swing_only: {batches.MGCORE_SWING ? "CALCOLATO · EXPERIMENTAL" : "NON_DISPONIBILE"}. Non approvato come default. Conferma empirica separata dal riconoscimento.</p>
      <div data-testid="recognizer-counts" className="text-xs">{SOURCES.map((s) => {
        const a = allRows.filter((r) => r.source === s);
        return <p key={s}>{s}: riconosciute {a.length} · attive temporali {a.filter((r) => r.usable_at_cutoff).length} · storiche non usabili {a.filter((r) => ["INVALIDATED", "ARCHIVED", "SUPERSEDED", "BROKEN"].includes(r.status)).length} · note non ancora attive {a.filter((r) => r.valid_from > cutoff).length} · ancore confermate {a.filter((r) => r.anchors.every((x) => x.available_at <= cutoff)).length} · validate empiricamente 0 · con definizioni {a.filter((r) => r.open_definitions.length).length}</p>;
      })}</div>
      <div className="text-xs">{[...new Set(allRows.map((r) => r.family))].map((f) => <label className="mr-2" key={f}><input type="checkbox" aria-label={`Famiglia ${f}`} checked={families[f] !== false} onChange={(e) => setFamilies((v) => ({ ...v, [f]: e.target.checked }))} />{f} ({allRows.filter((r) => r.family === f).length})</label>)}</div>
      <label className="block text-xs">Importa export autorizzato<input type="file" aria-label="Importa export" accept="application/json,.json" disabled={!ready} onChange={importFile} /></label>
      <label className="block text-xs">Aggiungi seconda fonte<input type="file" aria-label="Aggiungi fonte" accept="application/json,.json" disabled={!ready} onChange={importSecond} /></label>
      <label className="block text-xs">Cutoff overlay (epoch secondi, {context.clock_basis || "orologio non verificato"})<input className={btn} aria-label="Cutoff overlay" type="number" disabled={meta?.recognizer_lab} value={meta?.recognizer_lab ? meta.cutoff : cutoffInput} onChange={(e) => setCutoffInput(e.target.value)} /></label>
      <p className="text-xs">{meta?.recognizer_lab ? `Server ${meta.lab_mode}: solo barre chiuse; cutoff server. IMPORTED resta distinto da COMPUTED_PRODUCER. Manuali retrospettive escluse dal replay decisionale.` : "Senza cutoff nessuna struttura automatica. Filtro degli overlay, NON replay protetto dei prezzi/API. Annotazioni manuali: disponibilità causale non attestata; disattivarle per ispezione causale."}</p>
      <p role="status" className="text-xs">{message}</p>
      {picked && <pre data-testid="structure-inspector" className="text-[10px] whitespace-pre-wrap break-all max-h-60 overflow-auto border rounded p-1">{JSON.stringify(picked, null, 2)}</pre>}
      <details data-testid="structure-list"><summary className="text-xs">Elenco strutture visibili ({rows.length}); nascoste dai filtri {allRows.length - rows.length}</summary>
        <ul>{rows.map((r) => <li key={`${r.source}:${r.id}`}><button className={btn} data-structure-id={`${r.source}:${r.id}`} onClick={() => setSelected(`${r.source}:${r.id}`)}>{r.source} · {r.type} · {r.status} · {r.output_kind} · {r.confirmation}{r.experimental ? " EXP" : ""}{!r.usable_at_cutoff ? " · NOT_USABLE_AT_CUTOFF" : ""}{!r.shape ? " · NON_SUPPORTATO" : ""}</button></li>)}</ul>
      </details>
      <p className="text-xs">Coppia esplicita: differenze descrittive, nessuna soglia di corrispondenza inventata.</p>
      {pair.map((value, i) => <select className={btn} key={i} aria-label={`Confronto ${i + 1}`} value={value} onChange={(e) => setPair((v) => v.map((x, j) => i === j ? e.target.value : x))}><option value="">Seleziona struttura</option>{pool.map((r) => <option key={`${r.source}:${r.id}`} value={`${r.source}:${r.id}`}>{r.source}:{r.id}</option>)}</select>)}
      <pre className="text-[10px] whitespace-pre-wrap">{JSON.stringify(comparison, null, 2)}</pre>
      <p className="text-xs">Validazioni, zone di ruolo e intersezioni: NON_DISPONIBILE senza export attestato. OPEN_DEFINITION resta ambiguità, non errore del riconoscitore.</p>
    </details>
  </>;
}

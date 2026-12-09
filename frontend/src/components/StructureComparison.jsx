import { useEffect, useMemo, useRef, useState } from "react";
import GeometryLayer from "./GeometryLayer";
import { buildScene, linearTimeAxis, TF_SECONDS } from "@/lib/geometry/geometryMath";
import { COLORS, SOURCES, readStructureExport, structuresAt, renderGeometry, compareStructures } from "@/lib/geometry/structureAdapter";

/** Read-only projection on the EXISTING chart using its time/price transforms. */
export function StructureOverlay({ chartRef, seriesRef, bars, tf, rows, onSelect, epoch }) {
  const host = useRef(null);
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
            next = rows.flatMap((r) => {
              const geometry = renderGeometry(r);
              if (!geometry) return [];
              const projected = buildScene(geometry, ctx);
              if (Number.isFinite(geometry.mid)) {
                projected.prims.push(...buildScene({ type: "hline", anchors: [{ t: r.origin_at, price: geometry.mid }] }, ctx).prims);
              }
              return [{ row: r, ...projected }];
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
  }, [chartRef, seriesRef, bars, tf, rows, epoch]);
  return <svg ref={host} className="absolute inset-0 w-full h-full pointer-events-none z-10" aria-label="Overlay riconoscitori" data-testid="structure-overlay">
    {scene.filter(({ row }) => currentRows.has(row)).map(({ row, prims, handles }) => <g key={`${row.source}:${row.id}`} data-geo-ui="true" style={{ pointerEvents: "visibleStroke", cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); onSelect(`${row.source}:${row.id}`); }} opacity={row.status === "INVALIDATED" ? 0.3 : 1}>
      {prims.map((p, i) => p.kind === "line"
        ? <line key={i} x1={p.x1} y1={p.y1} x2={p.x2} y2={p.y2} stroke={COLORS[row.source]} strokeWidth="2" strokeDasharray={row.type === "DIAGONAL_BODY" ? "3 3" : row.source === "TE03" ? "8 4" : undefined} />
        : p.kind === "rect" ? <rect key={i} x={p.x} y={p.y} width={p.w} height={p.h} fill={COLORS[row.source]} fillOpacity="0.08" stroke={COLORS[row.source]} /> : null)}
      {handles.map((h) => <circle key={h.i} cx={h.x} cy={h.y} r="5" fill={COLORS[row.source]}><title>{row.source}: {row.type} · {row.anchors[h.i]?.origin}</title></circle>)}
      {handles[0] && <text x={handles[0].x + 7} y={handles[0].y - 7} fontSize="10" fill={COLORS[row.source]}>{row.source} · {row.type}</text>}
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
  const [visible, setVisible] = useState({ MANUAL: true, TE03: true, MGCORE: true });
  const [message, setMessage] = useState("");
  const [cutoffInput, setCutoffInput] = useState("");
  const [selected, setSelected] = useState(null);
  const [pair, setPair] = useState(["", ""]);
  const generation = useRef(0), mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; generation.current += 1; }; }, []);
  const cutoff = cutoffInput === "" ? null : Number(cutoffInput);
  const rows = useMemo(() => SOURCES.flatMap((s) => visible[s] ? structuresAt(batches[s], cutoff, context) : []), [batches, cutoff, context, visible]);
  const picked = rows.find((r) => `${r.source}:${r.id}` === selected);
  const comparison = compareStructures(rows.find((r) => `${r.source}:${r.id}` === pair[0]), rows.find((r) => `${r.source}:${r.id}` === pair[1]), cutoff);
  const ready = !!context.dataset_id && !!context.dataset_version && !!context.clock_basis && context.dataset_id === source && bars.length > 0;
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
    {visible.MANUAL && <GeometryLayer {...props} />}
    <StructureOverlay {...props} rows={ready ? rows : []} onSelect={setSelected} />
    <details className="absolute top-12 right-2 z-30 bg-card/95 border rounded p-2 max-w-[min(94vw,480px)] max-h-[75%] overflow-auto" data-testid="structure-comparison" onClick={(e) => e.stopPropagation()}>
      <summary className="text-xs cursor-pointer">Confronto geometrico · export locale</summary>
      <p className="text-xs">MANUAL / TE-03 / mgcore. CANDIDATE_UNVERIFIED. Nessun segnale operativo.</p>
      <div className="flex gap-2 my-2">{["MANUAL", ...SOURCES].map((s) => <label key={s} className="text-xs"><input type="checkbox" aria-label={`Mostra ${s}`} checked={visible[s]} onChange={(e) => setVisible((v) => ({ ...v, [s]: e.target.checked }))} /> {s}</label>)}</div>
      <p className="text-xs">TE-03: {batches.TE03 ? "EXPORT_LOCALE" : "NON_DISPONIBILE"} · mgcore: {batches.MGCORE ? "EXPORT_LOCALE" : "NON_DISPONIBILE"}</p>
      <label className="block text-xs">Importa export autorizzato<input type="file" aria-label="Importa export" accept="application/json,.json" disabled={!ready} onChange={importFile} /></label>
      <label className="block text-xs">Aggiungi seconda fonte<input type="file" aria-label="Aggiungi fonte" accept="application/json,.json" disabled={!ready} onChange={importSecond} /></label>
      <label className="block text-xs">Cutoff overlay (epoch secondi, {context.clock_basis || "orologio non verificato"})<input className={btn} aria-label="Cutoff overlay" type="number" value={cutoffInput} onChange={(e) => setCutoffInput(e.target.value)} /></label>
      <p className="text-xs">Senza cutoff nessuna struttura automatica. Filtro degli overlay, NON replay protetto dei prezzi/API. Annotazioni manuali: disponibilità causale non attestata; disattivarle per ispezione causale.</p>
      <p role="status" className="text-xs">{message}</p>
      <ul>{rows.map((r) => <li key={`${r.source}:${r.id}`}><button className={btn} onClick={() => setSelected(`${r.source}:${r.id}`)}>{r.source} · {r.type} · {r.status}{!r.usable_at_cutoff ? " · NOT_YET_ELIGIBLE" : ""}{!r.shape ? " · NON_SUPPORTATO" : ""}</button></li>)}</ul>
      {picked && <pre data-testid="structure-inspector" className="text-[10px] whitespace-pre-wrap break-all">{JSON.stringify(picked, null, 2)}</pre>}
      <p className="text-xs">Coppia esplicita: differenze descrittive, nessuna soglia di corrispondenza inventata.</p>
      {pair.map((value, i) => <select className={btn} key={i} aria-label={`Confronto ${i + 1}`} value={value} onChange={(e) => setPair((v) => v.map((x, j) => i === j ? e.target.value : x))}><option value="">Seleziona struttura</option>{rows.map((r) => <option key={`${r.source}:${r.id}`} value={`${r.source}:${r.id}`}>{r.source}:{r.id}</option>)}</select>)}
      <pre className="text-[10px] whitespace-pre-wrap">{JSON.stringify(comparison, null, 2)}</pre>
      <p className="text-xs">Validazioni, zone di ruolo e intersezioni: NON_DISPONIBILE senza export attestato. OPEN_DEFINITION resta ambiguità, non errore del riconoscitore.</p>
    </details>
  </>;
}

import React, { act } from "react";
import { createRoot } from "react-dom/client";
import StructureComparison, { StructureOverlay } from "./StructureComparison";
import { readStructureExport, structuresAt } from "@/lib/geometry/structureAdapter";
import fixture from "@/lib/geometry/fixtures/mgcore_synthetic.json";
import connected from "@/lib/geometry/fixtures/connected_synthetic_sample.json";
import api from "@/lib/api";
import LabReplayControls from "./LabReplayControls";
jest.mock("@/lib/api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));
jest.mock("./GeometryLayer", () => () => <div data-testid="existing-manual-layer" />);
const clone = (x) => JSON.parse(JSON.stringify(x));
const props = () => ({ meta: { dataset_id: fixture.dataset_id, dataset_version: fixture.dataset_version, clock_basis: "UTC" },
  source: fixture.dataset_id, symbol: "GOLD", tf: "M15", bars: [{ time: 1700000000 }], epoch: 1,
  chartRef: { current: null }, seriesRef: { current: null } });
const end = Math.max(...fixture.records.map((r) => r.available_at / 1000)) + 100000;
let root, host;
const q = (s) => host.querySelector(s);
const label = (name) => q(`[aria-label="${name}"]`);
const buttons = () => host.querySelectorAll("li button");
const inspector = () => q('[data-testid="structure-inspector"]');
const flush = async () => { for (let i=0;i<5;i++) await act(async () => { await Promise.resolve(); }); };
beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
async function render(p = props(), key = "A") { await act(async () => root.render(<StructureComparison key={key} {...p} />)); }
async function click(el) { await act(async () => el.dispatchEvent(new MouseEvent("click",{bubbles:true}))); }
async function cutoff(value) { await act(async () => { const el=label("Cutoff overlay"); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(el,String(value)); el.dispatchEvent(new Event("input",{bubbles:true})); }); }
async function upload(name, data, text) { await act(async () => { const el=label(name); Object.defineProperty(el,"files",{configurable:true,value:[{size:500,text:text || (async () => JSON.stringify(data))}]}); el.dispatchEvent(new Event("change",{bubbles:true})); }); await flush(); }
async function imported() { await upload("Importa export", fixture); expect(host.textContent).toContain("MGCORE: 7 record importati"); await cutoff(end); }

test("existing manual tools preserved; unavailable engines never load a default demo", async () => {
 await render(); expect(q('[data-testid="existing-manual-layer"]')).not.toBeNull();
 expect(host.textContent).toContain("TE-03: NON_DISPONIBILE"); expect(buttons()).toHaveLength(0);
 await click(label("Mostra MANUAL")); expect(q('[data-testid="existing-manual-layer"]')).toBeNull();
});
test("import -> cutoff -> inspection preserves provenance, anchor times and open definitions", async () => {
 await render(); await upload("Importa export",fixture); expect(buttons()).toHaveLength(0); await cutoff(end);
 await click(buttons()[0]); for(const k of ["MGCORE","CANDIDATE_UNVERIFIED","open_definitions","available_at","origin_at","version","anchors","UTC"]) expect(inspector().textContent).toContain(k);
});
test("independent toggles preserve other source and manual layer", async () => {
 await render(); await imported(); const te=clone(fixture);te.source="TE03";te.records.forEach(r=>{r.source="TE03";});
 await upload("Aggiungi fonte",te);expect(buttons()).toHaveLength(14);await click(label("Mostra MGCORE"));expect(buttons()).toHaveLength(7);
 expect(q('[data-testid="existing-manual-layer"]')).not.toBeNull();await click(label("Mostra TE03"));expect(buttons()).toHaveLength(0);
});
test("failed replacement immediately clears populated inspector and all cached projection", async () => {
 await render();await imported();await click(buttons()[0]);expect(inspector()).not.toBeNull();
 await upload("Importa export",{...fixture,records:[...fixture.records,{id:"bad"}]});expect(inspector()).toBeNull();expect(buttons()).toHaveLength(0);expect(host.textContent).toContain("UNAVAILABLE");
});
test("late import cannot restore old rows after identity remount", async () => {
 let resolve;const pending=new Promise(r=>{resolve=r;});const p=props();await render(p);await upload("Importa export",fixture,()=>pending);
 await render({...p,meta:{...p.meta,dataset_version:"B"}},"B");await act(async()=>resolve(JSON.stringify(fixture)));await flush();
 expect(host.textContent).not.toContain("record importati");expect(host.textContent).toContain("TE-03: NON_DISPONIBILE");
});
test("backward cutoff clears structures and inspector", async () => {
 await render();await imported();await click(buttons()[0]);await cutoff(1);expect(buttons()).toHaveLength(0);expect(inspector()).toBeNull();
});
test("clock mismatch refuses batch and missing dataset identity disables import", async () => {
 const p=props();await render(p);await upload("Importa export",{...fixture,clock_basis:"TERMINAL_UNVERIFIED"});expect(host.textContent).toContain("UNAVAILABLE");
 await render({...p,meta:null});expect(label("Importa export").disabled).toBe(true);
});
test("timeframe changes preserve canonical inspector coordinates", async () => {
 const p=props();await render(p);await imported();await click(buttons()[0]);const a=inspector().textContent;
 await render({...p,tf:"H4"});expect(inspector().textContent).toBe(a);
});
test("actual SVG projection uses existing chart transform; selection works; empty rows clear old drawn geometry", async () => {
 const p=props(), context={...p.meta,symbol:p.symbol};
 const rows=structuresAt(readStructureExport(fixture,context),end,context);
 const onSelect=jest.fn();const oldRaf=global.requestAnimationFrame,oldCancel=global.cancelAnimationFrame;
 global.requestAnimationFrame=jest.fn(()=>1);global.cancelAnimationFrame=jest.fn();
 const ts={logicalToCoordinate:i=>i*100,width:()=>800};
 const chartRef={current:{timeScale:()=>ts,paneSize:()=>({height:600})}},seriesRef={current:{priceToCoordinate:price=>600-(price-2900)}};
 const b=[{time:1699999000},{time:1700100000}];
 try {
  await act(async()=>root.render(<StructureOverlay {...p} bars={b} rows={rows} chartRef={chartRef} seriesRef={seriesRef} onSelect={onSelect}/>));
  expect(host.querySelectorAll('svg g')).toHaveLength(7);expect(host.querySelectorAll('svg rect').length).toBeGreaterThan(0);expect(host.querySelectorAll('svg line').length).toBeGreaterThan(0);
  await click(q('svg g'));expect(onSelect).toHaveBeenCalledWith(`MGCORE:${rows[0].id}`);
  await act(async()=>root.render(<StructureOverlay {...p} bars={b} rows={[]} chartRef={chartRef} seriesRef={seriesRef} onSelect={onSelect}/>));
  expect(host.querySelectorAll('svg g')).toHaveLength(0);
 } finally {global.requestAnimationFrame=oldRaf;global.cancelAnimationFrame=oldCancel;}
});
test("out-of-order imports: late A cannot overwrite a completed B import", async () => {
 let resolve;const pending=new Promise(r=>{resolve=r;});await render();await upload("Importa export",fixture,()=>pending);
 const te=clone(fixture);te.source="TE03";te.records.forEach(r=>{r.source="TE03";});
 await upload("Importa export",te);await act(async()=>resolve(JSON.stringify(fixture)));await flush();await cutoff(end);
 expect(host.textContent).toContain("TE03: 7 record importati");expect(host.textContent).not.toContain("MGCORE: 7 record importati");expect(buttons()).toHaveLength(7);
});

function connectedProps() {
 const d=connected.batches[0];return {...props(),source:d.dataset_id,meta:{dataset_id:d.dataset_id,dataset_version:d.dataset_version,clock_basis:d.clock_basis,
   recognizer_lab:true,lab_mode:"EXPLORE",cutoff:connected.state.cutoff,snapshot_generation:connected.state.generation},tf:"M15"};
}
test("connected producer call is explicit and atomically publishes all three sources", async()=>{
 api.get.mockResolvedValue({data:connected});await render(connectedProps());
 expect(buttons()).toHaveLength(0);await click(q('[data-testid="recognizer-calculate"]'));await flush();
 expect(api.get.mock.calls.at(-1)[0]).toBe("/chart/lab/recognize?tf=M15");
 expect(host.textContent).toContain("COMPUTED_PRODUCER");
 expect(buttons()).toHaveLength(connected.batches.reduce((n,b)=>n+b.records.length,0));
 expect(label("Cutoff overlay").disabled).toBe(true);
});
test("family filter hides explicitly without changing recognition counts", async()=>{
 api.get.mockResolvedValue({data:connected});await render(connectedProps());await click(q('[data-testid="recognizer-calculate"]'));await flush();
 const counts=q('[data-testid="recognizer-counts"]').textContent,n=buttons().length;
 await click(label("Famiglia H_WICK"));expect(buttons().length).toBeLessThan(n);
 expect(q('[data-testid="recognizer-counts"]').textContent).toBe(counts);
});
test("producer failure clears existing records and a populated inspector", async()=>{
 api.get.mockResolvedValue({data:connected});await render(connectedProps());await click(q('[data-testid="recognizer-calculate"]'));await flush();
 await click(buttons()[0]);expect(inspector()).not.toBeNull();api.get.mockRejectedValue(new Error("unavailable"));
 await click(q('[data-testid="recognizer-calculate"]'));await flush();expect(buttons()).toHaveLength(0);expect(inspector()).toBeNull();
 expect(host.textContent).toContain("UNAVAILABLE");
});
test("stale producer generation or partially bad batches publish nothing", async()=>{
 const bad=clone(connected);bad.state.generation+=1;api.get.mockResolvedValue({data:bad});await render(connectedProps());
 await click(q('[data-testid="recognizer-calculate"]'));await flush();expect(buttons()).toHaveLength(0);
 const mixed=clone(connected);mixed.batches[1].records.push({id:"malformed"});api.get.mockResolvedValue({data:mixed});
 await click(q('[data-testid="recognizer-calculate"]'));await flush();expect(buttons()).toHaveLength(0);
});
test("pending producer completion after replay session remount cannot publish old data", async()=>{
 let resolve;const pending=new Promise(r=>{resolve=r;});api.get.mockReturnValue(pending);await render(connectedProps());
 await click(q('[data-testid="recognizer-calculate"]'));const signal=api.get.mock.calls.at(-1)[1].signal;
 await render({...connectedProps(),meta:{...connectedProps().meta,lab_mode:"REPLAY"}},"newReplay");
 expect(signal.aborted).toBe(true);await act(async()=>resolve({data:connected}));await flush();
 expect(buttons()).toHaveLength(0);expect(q('[data-testid="existing-manual-layer"]')).toBeNull();
});
test("switching replay authority masks existing data BEFORE waiting on HTTP", async()=>{
 let resolve;const pending=new Promise(r=>{resolve=r;});const events=[];
 api.post.mockImplementation(()=>{events.push("request");return pending;});
 const onReload=jest.fn();
 await act(async()=>root.render(<LabReplayControls meta={{recognizer_lab:true,lab_mode:"EXPLORE",start:100,cutoff:1000,snapshot_generation:1}} tf="M15" onHide={()=>events.push("masked")} onReload={onReload}/>));
 await click(q('[data-testid="lab-new-replay"]'));expect(events).toEqual(["masked","request"]);expect(onReload).not.toHaveBeenCalled();
 await act(async()=>resolve({data:{}}));expect(onReload).toHaveBeenCalledTimes(1);
});
test("failed replay transition never reloads full history as fallback", async()=>{
 api.post.mockRejectedValue(new Error("503"));const onReload=jest.fn(),onFailure=jest.fn();
 await act(async()=>root.render(<LabReplayControls meta={{recognizer_lab:true,lab_mode:"REPLAY",start:100,cutoff:1000,snapshot_generation:1}} tf="M15" onHide={()=>{}} onReload={onReload} onFailure={onFailure}/>));
 await click(q('[data-testid="lab-advance"]'));await flush();expect(onReload).not.toHaveBeenCalled();expect(onFailure).toHaveBeenCalledTimes(1);
});
test("timeframe change aborts pending computed request and rejects the late old-TF result",async()=>{
 let resolve;const pending=new Promise(r=>{resolve=r;});api.get.mockReturnValue(pending);await render(connectedProps());
 await click(q('[data-testid="recognizer-calculate"]'));const signal=api.get.mock.calls.at(-1)[1].signal;
 await render({...connectedProps(),tf:"H1"});expect(signal.aborted).toBe(true);
 await act(async()=>resolve({data:connected}));await flush();expect(buttons()).toHaveLength(0);
});

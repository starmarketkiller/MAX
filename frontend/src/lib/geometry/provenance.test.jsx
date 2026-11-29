// FINAL-FIX-01 — provenienza dell'autore: un dato non autenticato non viene mai presentato come verificato (helper + etichetta reale nel pannello di scoperta).
import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { authorProvenance } from "./provenance";
import DiscoveryPanel from "@/components/DiscoveryPanel";
import { eventCard } from "@/test/multichart.fixtures";

test("autenticato solo se il server lo dichiara esplicitamente (author_verified === true)", () => {
  expect(authorProvenance({ author: "alice", author_verified: true, imported_by: null })).toEqual({ verified: true, text: "alice" });
});

test("importato: l'autore e' DICHIARATO e l'importatore e' indicato; mai verificato", () => {
  const p = authorProvenance({ author: "alice", author_verified: false, imported_by: "bob" });
  expect(p.verified).toBe(false);
  expect(p.text).toBe("alice (dichiarato; importato da bob)");
});

test("campo assente / valori non booleani = NON verificato (conservativo)", () => {
  for (const v of [undefined, null, "true", 1, "yes"]) {
    expect(authorProvenance({ author: "alice", author_verified: v }).verified).toBe(false);
  }
  expect(authorProvenance({ author: "alice" }).text).toBe("alice (dichiarato; non verificato)");
  expect(authorProvenance(null)).toEqual({ verified: false, text: "n/d (dichiarato; non verificato)" });
});

test("un 'imported_by' presente non rende mai verificato l'autore dichiarato", () => {
  expect(authorProvenance({ author: "alice", author_verified: false, imported_by: "alice" }).verified).toBe(false);
});

describe("etichetta nel pannello di scoperta", () => {
  let root; let host;
  beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); });
  afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
  const props = (ev) => ({
    events: [ev], selectedEventId: ev.event_id, setSelectedEventId: () => {}, draft: {}, setDraft: () => {}, tool: "select", setTool: () => {}, units: { pip_size: 0.1 }, symbol: "GOLD",
    createFromDraft: async () => ev, update: async () => ev, archive: async () => ev, nav: { goTo() {}, openMultiscale() {}, back() {}, forward() {} }, geoms: [], selectedGeomId: null,
    structForm: { kind: "IMPULSE", scale: "MAJOR", parent_id: null }, setStructForm: () => {}, eventWindow: { pre: 70, post: 30 }, setEventWindow: () => {}, compare: async () => ({}),
    status: { state: "idle" }, note: null, setNote: () => {},
  });
  const q = (id) => host.querySelector(`[data-testid="${id}"]`);

  test("scheda importata: marcata come NON verificata e con l'importatore", async () => {
    await act(async () => { root.render(<DiscoveryPanel {...props(eventCard({ author: "alice", author_verified: false, imported_by: "bob" }))} />); });
    expect(q("lab-author").getAttribute("data-author-verified")).toBe("false");
    expect(q("lab-author").textContent).toBe("alice (dichiarato; importato da bob)");
  });

  test("scheda creata dall'utente autenticato: verificata, senza diciture di dubbio", async () => {
    await act(async () => { root.render(<DiscoveryPanel {...props(eventCard({ author: "alice", author_verified: true, imported_by: null }))} />); });
    expect(q("lab-author").getAttribute("data-author-verified")).toBe("true");
    expect(q("lab-author").textContent).toBe("alice");
  });
});

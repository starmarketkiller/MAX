import { useState } from "react";
import api from "@/lib/api";

/** Local synthetic controller only. Decision clients never receive this controller cookie. */
export default function LabReplayControls({ meta, tf, onReload, onHide = () => {}, onFailure = () => {} }) {
  const [cutoff, setCutoff] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (!meta?.recognizer_lab) return null;
  async function change(mode) {
    setBusy(true); setMessage("");
    onHide(); // Mask full-history prices/overlays BEFORE changing session authority or waiting on HTTP.
    try {
      if (mode === "ADVANCE") {
        await api.post("/chart/lab/advance", { cutoff: Number(cutoff || meta.cutoff + 900), expected_generation: meta.snapshot_generation });
      } else {
        await api.post("/chart/lab/new", { mode, cutoff: Number(cutoff || meta.start + 3600) });
      }
      await onReload();
    } catch { setMessage("Transizione rifiutata; nessun fallback a storico completo."); onFailure(); }
    finally { setBusy(false); }
  }
  async function receipt() {
    setBusy(true);
    try {
      await api.post("/chart/lab/decisions", { expected_generation: meta.snapshot_generation, tf, structure_ids: [], outcome: "WAIT" });
      setMessage("WAIT simulato registrato immutabilmente sullo snapshot server; nessun ordine.");
    } catch { setMessage("Decisione rifiutata o gia registrata per questa generazione."); }
    finally { setBusy(false); }
  }
  return <div data-testid="lab-replay-controls" className="px-3 py-2 border-b text-xs flex flex-wrap items-center gap-2">
    <strong>SYNTHETIC · {meta.lab_mode} · T={meta.cutoff} · gen {meta.snapshot_generation}</strong>
    <label>Timestamp server <input aria-label="Lab cutoff" type="number" value={cutoff} onChange={(e) => setCutoff(e.target.value)} className="bg-card border rounded px-1 w-36" /></label>
    <button disabled={busy} onClick={() => change("REPLAY")} data-testid="lab-new-replay">Nuova sessione REPLAY</button>
    <button disabled={busy} onClick={() => change("EXPLORE")} data-testid="lab-new-explore">Nuova sessione ESPLORA</button>
    <button disabled={busy || meta.lab_mode !== "REPLAY"} onClick={() => change("ADVANCE")} data-testid="lab-advance">Avanza T</button>
    <button disabled={busy || meta.lab_mode !== "REPLAY"} onClick={receipt}>Registra WAIT simulato</button>
    <span role="status">{message}</span>
    <span>Controller locale distinto dalle capability decisionali. Sessioni e memoria REPLAY/ESPLORA separate; non riusare un agente che ha gia visto il futuro.</span>
  </div>;
}

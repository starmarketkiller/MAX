"""Distinct local agent identities. Inference is SEQUENTIAL (one model resident at a time) through the existing
ollama_worker.call_local_model, which applies the Resource Governor (lease + measured RAM admission).

Identities are persisted (state_dir/agents/<id>.json) with role, model and prompt hash; every inference is
recorded as a message with the prompt hash, so the reviewer's dependency on the implementer's output is checkable:
the reviewer prompt embeds the implementation message's content and its content_sha256."""
import json
import re
import time

from orchestrator_v1.core import ollama_worker as ow

from . import common, messages

NUM_CTX = 4096

IDENTITIES = {
    "agent-a": {"id": "agent-a", "role": "ANALYSIS_IMPLEMENTATION", "model": "qwen2.5:3b-instruct",
                "fallback_models": ["gemma3:4b"],
                "system": "Sei Agent A di NEXUS: analizzi una specifica e scrivi codice Python corretto, semplice e completo."},
    "agent-b": {"id": "agent-b", "role": "REVIEW_DEFECT_DETECTION", "model": "ministral-3:3b",
                "fallback_models": ["gemma3:4b"],
                "system": "Sei Agent B di NEXUS: revisioni il codice di un altro agente, trovi errori e proponi correzioni precise. Non scrivi tu la soluzione completa."},
    "jarvis": {"id": "jarvis", "role": "COORDINATION_SUPERVISION_RESOURCES", "model": None,
               "system": "Coordinatore deterministico: assegna, controlla risorse, applica i gate. Non approva codice."},
}


def register_identities():
    out = {}
    for ident in IDENTITIES.values():
        card = dict(ident, system_sha256=common.sha256_text(ident["system"]))
        path = common.state_dir() / "agents" / (ident["id"] + ".json")
        old = common.read_json(path, {})
        card["created_at"] = old.get("created_at") or common.now_iso()
        card["last_active_at"] = old.get("last_active_at")
        card["inferences"] = old.get("inferences", 0)
        common.atomic_write_json(path, card)
        out[ident["id"]] = card
    return out


def _touch(agent_id, n=1):
    path = common.state_dir() / "agents" / (agent_id + ".json")
    card = common.read_json(path, {})
    card["last_active_at"] = common.now_iso()
    card["inferences"] = card.get("inferences", 0) + n
    common.atomic_write_json(path, card)


def infer(agent_id, prompt, *, json_mode=False, model=None, timeout=300, num_predict=900, temperature=0.2):
    """One local inference as `agent_id`. Returns dict with success, text, model, timings, prompt_sha256."""
    ident = IDENTITIES[agent_id]
    chosen = model or ident["model"]
    full = ident["system"] + "\n\n" + prompt
    t0 = time.time()
    res = ow.call_local_model(full, model=chosen, num_ctx=NUM_CTX, timeout=timeout, json_mode=json_mode,
                              temperature=temperature, num_predict=num_predict, keep_alive="2m")
    res = dict(res)
    res["agent_id"] = agent_id
    res["prompt_sha256"] = common.sha256_text(full)
    res["prompt_chars"] = len(full)
    res["wall_total_s"] = round(time.time() - t0, 2)
    common.append_jsonl(common.state_dir() / "inference_usage.jsonl", {
        "at": common.now_iso(), "agent": agent_id, "model": chosen, "success": res.get("success"),
        "error": res.get("error"), "wall_s": res.get("wall_seconds"), "eval_count": res.get("eval_count"),
        "prompt_eval_count": res.get("prompt_eval_count"), "tps": res.get("tokens_per_second"),
        "endpoint": ow.OLLAMA_BASE, "premium": False})
    if res.get("success"):
        _touch(agent_id)
    return res


_CODE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S | re.I)


def extract_code(text):
    if not text:
        return ""
    blocks = _CODE.findall(text)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    return text.strip() + "\n"


def numbered(code):
    return "\n".join("%3d| %s" % (i, line) for i, line in enumerate(code.splitlines(), 1))


def implementer_prompt(spec, lessons, previous=None):
    p = ["SPECIFICA ESEGUIBILE (contratto):", json.dumps(spec["contract"], ensure_ascii=False),
         "Scrivi il modulo Python completo `%s.py` che definisce `%s`. Segui ESATTAMENTE i passi di \"algorithm\" se presenti." % (spec["module"], spec["function"]),
         "Vincoli: solo la libreria standard tra questi moduli: %s. Nessun I/O, nessuna rete, nessun print." % ", ".join(spec["allowed_imports"] or ["nessuno"]),
         "Rispondi SOLO con un blocco ```python ... ```."]
    if lessons:
        p.insert(1, "LEZIONI DA MISSIONI PRECEDENTI (Failure Memory):\n- " + "\n- ".join(lessons))
    if previous:
        p.append("\nIL TUO TENTATIVO PRECEDENTE:\n```python\n" + previous["code"] + "```")
        if previous.get("test_output"):
            p.append("ESITO DEI TEST DETERMINISTICI (falliti):\n" + previous["test_output"][:1800])
        if previous.get("review"):
            p.append("REVISIONE DI AGENT B (msg %s):\n%s" % (previous.get("review_msg_id"), json.dumps(previous["review"], ensure_ascii=False)[:1800]))
        p.append("Correggi il codice tenendo conto di tutto. Rispondi SOLO con il blocco di codice completo.")
    return "\n\n".join(p)


def reviewer_prompt(spec, impl_msg, test_summary):
    code = impl_msg["content"]
    return "\n\n".join([
        "Revisiona l'implementazione scritta da %s (messaggio %s, code_id %s)." % (impl_msg["from"], impl_msg["msg_id"], impl_msg["content_sha256"][:8]),
        "SPECIFICA:", json.dumps(spec["contract"], ensure_ascii=False),
        "CODICE CON NUMERI DI RIGA:", numbered(code),
        "ESITO DEI TEST DETERMINISTICI ESEGUITI IN CONFINAMENTO: " + test_summary,
        ("Rispondi in JSON con le chiavi: \"code_id\" (copia il code_id indicato sopra), "
         "\"verdict\" (\"APPROVE\" oppure \"REQUEST_CHANGES\"), \"issues\" (lista di oggetti con \"line\", \"problem\", \"fix\"). "
         "Approva solo se il codice rispetta la specifica e i test sono passati. Se i test sono falliti il verdetto deve essere REQUEST_CHANGES "
         "e devi spiegare la causa probabile.")])


def compact_failures(details):
    """Short 'case: expected vs got' lines for small models instead of full tracebacks."""
    out = []
    for d in details or []:
        lines = [l.rstrip() for l in d.get("trace", "").splitlines() if l.strip()]
        keep = [l for l in lines if not l.startswith(("Traceback", "  File", "- ", "+ ", "? ")) and not l.strip().startswith("self.")]
        out.append("%s -> %s" % (d.get("test", "?").split(" ")[0], " | ".join(keep[-3:])))
    return "\n".join(out)[:1500]


def diagnosis_prompt(spec, impl_msg, failures):
    return "\n\n".join([
        "I test deterministici hanno FALLITO sul codice di %s (messaggio %s, code_id %s)." % (impl_msg["from"], impl_msg["msg_id"], impl_msg["content_sha256"][:8]),
        "SPECIFICA:", json.dumps(spec["contract"], ensure_ascii=False),
        "CODICE CON NUMERI DI RIGA:", numbered(impl_msg["content"]),
        "CASI FALLITI (test -> atteso vs ottenuto):", failures,
        ("Trova la causa di ogni fallimento confrontando codice e specifica, e proponi la correzione precisa riga per riga. "
         "Rispondi in JSON con le chiavi: \"code_id\" (copia il code_id indicato sopra), \"verdict\": \"REQUEST_CHANGES\", "
         "\"issues\": lista di oggetti con \"line\", \"problem\", \"fix\".")])


def parse_review(text):
    data = ow.try_parse_json(text or "") if hasattr(ow, "try_parse_json") else None
    if not isinstance(data, dict):
        try:
            data = json.loads(text)
        except Exception:  # noqa: BLE001
            return None
    verdict = str(data.get("verdict", "")).upper().strip()
    if verdict not in ("APPROVE", "REQUEST_CHANGES"):
        return None
    issues = data.get("issues") if isinstance(data.get("issues"), list) else []
    cid = str(data.get("code_id") or data.get("reviewed_sha16") or "").strip().lower()
    return {"code_id": cid[:8], "verdict": verdict, "issues": issues[:12]}

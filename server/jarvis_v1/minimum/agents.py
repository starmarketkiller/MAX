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
    "agent-c": {"id": "agent-c", "role": "ADJUDICATION_SECOND_REVIEW", "model": "gemma3:4b", "fallback_models": [],
                "system": "Sei Agent C di NEXUS: arbitro indipendente. Decidi solo se il codice rispetta la specifica; le osservazioni di altri revisori che contraddicono la specifica vanno respinte."},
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


STOP_POLL_S = 1.0


def _cancellable(call, agent_id, model):
    """Runs the blocking inference in a worker thread and polls the owner STOP flag. On STOP the result is abandoned
    (never persisted, attempt not counted), the loop raises Stopped at once, and the model is asked to unload."""
    import threading
    box = {}
    th = threading.Thread(target=lambda: box.setdefault("r", call()), daemon=True, name="infer-" + agent_id)
    th.start()
    while th.is_alive():
        th.join(STOP_POLL_S)
        if th.is_alive() and common.stop_requested():
            common.append_jsonl(common.state_dir() / "loop_events.jsonl", {"at": common.now_iso(), "event": "STOP_DURING_INFERENCE",
                                                                            "agent": agent_id, "model": model})
            try:
                ow.release_model(model)
            except Exception:  # noqa: BLE001 - best effort
                pass
            raise common.Stopped("during_inference:" + agent_id)
    return box.get("r") or {"success": False, "error": "INFERENCE_THREAD_NO_RESULT"}


def prompt_sha(agent_id, prompt):
    return common.sha256_text(IDENTITIES[agent_id]["system"] + "\n\n" + prompt)


def infer(agent_id, prompt, *, json_mode=False, model=None, timeout=300, num_predict=900, temperature=0.2, cache=False):
    """One local inference as `agent_id`. Returns dict with success, text, model, timings, prompt_sha256.
    cache=True (MA03, only for low-temperature review/adjudication calls): an identical (agent, model, params, prompt)
    already answered successfully is served from the inference cache without calling the model again."""
    ident = IDENTITIES[agent_id]
    chosen = model or ident["model"]
    full = ident["system"] + "\n\n" + prompt
    key = None
    if cache:
        from . import policy
        key = policy.cache_key(agent_id, chosen, full, json_mode=json_mode, num_predict=num_predict, temperature=temperature)
        hit = policy.cache_get(key)
        if hit:
            common.append_jsonl(common.state_dir() / "inference_usage.jsonl", {
                "at": common.now_iso(), "agent": agent_id, "model": chosen, "success": True, "cached": True, "wall_s": 0,
                "endpoint": "inference_cache", "premium": False})
            return {"success": True, "response_text": hit["response_text"], "model": chosen, "agent_id": agent_id, "cached": True,
                    "prompt_sha256": common.sha256_text(full), "prompt_chars": len(full), "wall_seconds": 0, "wall_total_s": 0}
    # Resource Governor gap (MA2-F06): admission is evaluated BEFORE ollama_worker unloads this process's other models,
    # so our own resident model could block the next one until keep_alive expires. Release only models WE loaded.
    for m in sorted(getattr(ow, "_LOADED_BY_US", set())):
        if m != chosen:
            try:
                ow.release_model(m)
            except Exception:  # noqa: BLE001 - best effort, governor still decides
                pass
    t0 = time.time()
    res = _cancellable(lambda: ow.call_local_model(full, model=chosen, num_ctx=NUM_CTX, timeout=timeout, json_mode=json_mode,
                                                   temperature=temperature, num_predict=num_predict, keep_alive="2m"), agent_id, chosen)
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
        if key:
            from . import policy
            policy.cache_put(key, agent_id, chosen, res)
    return res


_CODE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S | re.I)


def extract_code(text):
    if not text:
        return ""
    blocks = _CODE.findall(text)
    code = max(blocks, key=len).strip() + "\n" if blocks else text.strip() + "\n"
    return strip_embedded_tests(code)


def strip_embedded_tests(code):
    """Deterministic worker (no inference): small models often append their own unittest classes and a __main__ runner,
    which the AST policy then refuses. Remove ONLY: `import unittest` / `from unittest ...`, classes deriving from
    unittest.TestCase / TestCase, and top-level `if __name__ == "__main__":` blocks. Anything else is left untouched;
    unparsable code is returned unchanged (the policy will report the syntax error)."""
    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    def is_test_class(n):
        return isinstance(n, ast.ClassDef) and any(
            (isinstance(b, ast.Attribute) and b.attr == "TestCase") or (isinstance(b, ast.Name) and b.id == "TestCase") for b in n.bases)
    def is_main(n):
        return isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"
    def is_ut_import(n):
        return (isinstance(n, ast.Import) and all(a.name.split(".")[0] == "unittest" for a in n.names)) or \
               (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "unittest")
    keep = [n for n in tree.body if not (is_test_class(n) or is_main(n) or is_ut_import(n))]
    if len(keep) == len(tree.body):
        return code
    tree.body = keep
    return ast.unparse(tree).strip() + "\n"


def render_contract(c):
    """MA03 (MA3-F16): the contract as plain text. JSON-encoding the contract doubled every backslash, so regular
    expressions such as \\d or \\b reached the models as '\\\\d' and were copied into non-raw strings. Plain text keeps
    regexes exactly as written; examples are shown as Python literals (repr)."""
    if not isinstance(c, dict):
        return str(c)
    out = []
    if c.get("signature"):
        out.append("Firma: " + str(c["signature"]))
    if c.get("rules"):
        out.append("Regole:\n" + "\n".join("- " + str(r) for r in c["rules"]))
    if c.get("algorithm"):
        out.append("Passi dell'algoritmo (seguili esattamente; le espressioni regolari vanno scritte come stringhe raw r'...'):\n" +
                   "\n".join("%d. %s" % (i, a) for i, a in enumerate(c["algorithm"], 1)))
    ex = c.get("examples") or {}
    if ex:
        out.append("Esempi (ingresso -> uscita, letterali Python):\n" + "\n".join("- %r -> %r" % (k, v) for k, v in ex.items()))
    for k, v in c.items():
        if k not in ("signature", "rules", "algorithm", "examples"):
            out.append("%s: %s" % (k, v))
    return "\n\n".join(out)


def numbered(code):
    return "\n".join("%3d| %s" % (i, line) for i, line in enumerate(code.splitlines(), 1))


def implementer_prompt(spec, lessons, previous=None, tests=None):
    p = ["SPECIFICA ESEGUIBILE (contratto):", render_contract(spec["contract"]),
         "Scrivi il modulo Python completo `%s.py` che definisce `%s`. Segui ESATTAMENTE i passi di \"algorithm\" se presenti." % (spec["module"], spec["function"]),
         "Vincoli: solo la libreria standard tra questi moduli: %s. Nessun I/O, nessuna rete, nessun print." % ", ".join(spec["allowed_imports"] or ["nessuno"]),
         "NON includere test, classi unittest ne' blocchi __main__: solo il modulo. Rispondi SOLO con un blocco ```python ... ```."]
    if tests:
        p.insert(2, "TEST DI ACCETTAZIONE (il tuo codice deve farli passare tutti; non scrivere casi speciali per i singoli valori dei test):\n```python\n" + tests + "```")
    if lessons:
        p.insert(1, "LEZIONI DA MISSIONI PRECEDENTI (Failure Memory):\n- " + "\n- ".join(lessons))
    if previous:
        p.append("\nIL TUO TENTATIVO PRECEDENTE:\n```python\n" + previous["code"] + "```")
        if previous.get("test_output"):
            p.append("ESITO DEI TEST DETERMINISTICI (falliti):\n" + previous["test_output"][:1800])
        if previous.get("review"):
            p.append("OSSERVAZIONI DI AGENT B (msg %s):\n%s" % (previous.get("review_msg_id"), json.dumps(previous["review"], ensure_ascii=False)[:1800]))
            p.append("Valuta OGNI osservazione di Agent B confrontandola con la specifica, gli esempi e i test: applica solo quelle corrette. "
                     "Se un'osservazione contraddice la specifica o gli esempi, NON applicarla e lascia invariato quel punto. "
                     "La specifica e i test deterministici prevalgono sempre.")
        p.append("Rispondi SOLO con il blocco di codice completo.")
    return "\n\n".join(p)


def reviewer_prompt(spec, impl_msg, test_summary):
    code = impl_msg["content"]
    return "\n\n".join([
        "Revisiona l'implementazione scritta da %s (messaggio %s, code_id %s)." % (impl_msg["from"], impl_msg["msg_id"], impl_msg["content_sha256"][:8]),
        "SPECIFICA:", render_contract(spec["contract"]),
        "CODICE CON NUMERI DI RIGA:", numbered(code),
        "ESITO DEI TEST DETERMINISTICI ESEGUITI IN CONFINAMENTO: " + test_summary,
        ("Rispondi in JSON con le chiavi: \"code_id\" (copia il code_id indicato sopra), "
         "\"verdict\" (\"APPROVE\" oppure \"REQUEST_CHANGES\"), \"issues\" (lista di AL MASSIMO 3 oggetti con \"line\", \"problem\", \"fix\", testi sotto 160 caratteri). "
         "Approva se il codice rispetta la specifica e gli esempi e i test sono passati. Segnala solo difetti reali e verificabili rispetto alla specifica: "
         "non chiedere modifiche che contraddicono gli esempi della specifica, ne' controlli di stile. Se i test sono falliti il verdetto deve essere REQUEST_CHANGES.")])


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
        "SPECIFICA:", render_contract(spec["contract"]),
        "CODICE CON NUMERI DI RIGA:", numbered(impl_msg["content"]),
        "CASI FALLITI (test -> atteso vs ottenuto):", failures,
        ("Trova la causa di ogni fallimento confrontando codice e specifica, e proponi la correzione precisa riga per riga. "
         "Rispondi in JSON con le chiavi: \"code_id\" (copia il code_id indicato sopra), \"verdict\": \"REQUEST_CHANGES\", "
         "\"issues\": lista di AL MASSIMO 3 oggetti con \"line\", \"problem\", \"fix\" (ogni testo sotto 160 caratteri).")])


_CID = re.compile(r'"(?:code_id|reviewed_sha16)"\s*:\s*"([0-9a-fA-F]{6,16})"')
_VERDICT = re.compile(r'"verdict"\s*:\s*"(APPROVE|REQUEST_CHANGES)"', re.I)
_ISSUE = re.compile(r'"line"\s*:\s*(\d+)\s*,\s*"problem"\s*:\s*"((?:[^"\\]|\\.)*)"?(?:\s*,\s*"fix"\s*:\s*"((?:[^"\\]|\\.)*))?', re.S)


def patch_prompt(spec, impl_msg, failures, tests):
    return "\n\n".join([
        "I test deterministici hanno FALLITO sul codice di %s (messaggio %s, code_id %s)." % (impl_msg["from"], impl_msg["msg_id"], impl_msg["content_sha256"][:8]),
        "SPECIFICA:", render_contract(spec["contract"]),
        "CODICE CON NUMERI DI RIGA:", numbered(impl_msg["content"]),
        "CASI FALLITI (test -> atteso vs ottenuto):", failures,
        ("Primo: scrivi 'code_id: <code_id>' e poi in al massimo 3 righe la causa di ogni fallimento. "
         "Secondo: proponi la correzione come codice COMPLETO del modulo in un unico blocco ```python```, modificando solo cio' che serve. "
         "Solo libreria standard tra: %s. Niente casi speciali per i singoli valori dei test.") % ", ".join(spec["allowed_imports"] or ["nessuno"])])


def split_patch(text):
    text = text or ""
    i = text.find("```")
    analysis = (text[:i] if i >= 0 else text).strip()[:1200]
    code = extract_code(text) if i >= 0 else ""
    m = re.search(r"code_id\W{0,4}([0-9a-fA-F]{8})", analysis)
    return analysis, code, (m.group(1).lower() if m else "")


def adjudication_prompt(spec, impl_msg, review, evidence):
    return "\n\n".join([
        "Arbitrato. Il codice di %s (messaggio %s, code_id %s) ha superato i test di accettazione E un oracolo indipendente con casi nascosti." % (
            impl_msg["from"], impl_msg["msg_id"], impl_msg["content_sha256"][:8]),
        "SPECIFICA:", render_contract(spec["contract"]),
        "CODICE CON NUMERI DI RIGA:", numbered(impl_msg["content"]),
        "OSSERVAZIONI DEL REVISORE (che chiede modifiche):", json.dumps(review.get("issues", []), ensure_ascii=False)[:1500],
        "EVIDENZE DETERMINISTICHE: " + evidence,
        ("Per ogni osservazione decidi se e' un difetto REALE rispetto alla specifica o se la contraddice/e' irrilevante. "
         "Rispondi in JSON: \"code_id\" (copia), \"verdict\": \"APPROVE\" se nessuna osservazione e' un difetto reale, altrimenti \"REQUEST_CHANGES\", "
         "\"issues\": solo i difetti reali (al massimo 3, testi sotto 160 caratteri).")])


def parse_review(text):
    """Strict JSON first; if the small model's JSON is truncated, salvage code_id, verdict and issues by pattern."""
    data = ow.try_parse_json(text or "")
    truncated = False
    if not isinstance(data, dict):
        raw = text or ""
        v = _VERDICT.search(raw)
        if not v:
            return None
        c = _CID.search(raw)
        data = {"code_id": c.group(1) if c else "", "verdict": v.group(1),
                "issues": [{"line": int(m.group(1)), "problem": m.group(2)[:300], "fix": (m.group(3) or "")[:300]} for m in _ISSUE.finditer(raw)]}
        truncated = True
    verdict = str(data.get("verdict", "")).upper().strip()
    if verdict not in ("APPROVE", "REQUEST_CHANGES"):
        return None
    issues = data.get("issues") if isinstance(data.get("issues"), list) else []
    cid = str(data.get("code_id") or data.get("reviewed_sha16") or "").strip().lower()
    return {"code_id": cid[:8], "verdict": verdict, "issues": issues[:6], "salvaged_from_truncated_json": truncated}

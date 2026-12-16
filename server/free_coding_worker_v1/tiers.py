#!/usr/bin/env python3
"""NEXUS TASK #0010 - i 3 tier non-premium di
routing_order=["DETERMINISTIC","LOCAL","FREE_ONLINE","CODEX"] (CODEX resta
l'escalation esistente, gestita dal Core/Provider Connector - non da
questo modulo). Ogni tier ritorna un esito onesto: 'non ho potuto
tentare' e' un esito diverso da 'ho tentato e fallito'."""
import os
import re
import sys

CORE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "orchestrator_v1", "core")
sys.path.insert(0, os.path.dirname(CORE_DIR))
from core import ollama_worker  # noqa: E402

_EMPTY_INIT_PATTERN = re.compile(
    r"\b(crea|create|aggiungi|add)\b.*\b(file\s+)?(__init__\.py)\b.*\b(vuoto|empty)\b", re.I)


def try_deterministic(objective, workspace):
    """Tier 1: SOLO trasformazioni mai ambigue. Deliberatamente NARROW per
    P0 - non un 'risolutore di codice generico' (sarebbe una fake
    precision). Oggi riconosce un solo pattern: creare un __init__.py
    vuoto in un path dell'allowlist che non esiste ancora."""
    if _EMPTY_INIT_PATTERN.search(objective or ""):
        targets = [p for p in workspace.allowed_paths if p.endswith("__init__.py")]
        if len(targets) == 1 and not workspace.read(targets[0]):
            workspace.write(targets[0], "")
            return {"matched": True, "changed_files": targets,
                   "reason": "pattern riconosciuto: crea __init__.py vuoto"}
    return {"matched": False, "changed_files": [], "reason": "nessun pattern deterministico "
          "riconosciuto per questo obiettivo - non e' un fallimento, e' il tier che passa la "
          "mano al successivo"}


def try_local(objective, workspace, target_paths, *, model="ministral-3:3b", timeout=120,
             feedback=None):
    """Tier 2: Ministral locale. Chiede il contenuto COMPLETO dei file da
    cambiare (non una diff - piu' affidabile da un modello 3B) come JSON.
    Nessuna scrittura reale: tutto resta nella workspace isolata."""
    if not ollama_worker.is_ollama_reachable(timeout=2):
        return {"attempted": False, "success": False, "changed_files": {},
               "reason": "Ollama non raggiungibile"}

    current = {p: workspace.read(p) for p in target_paths}
    feedback_block = f"\n\nIl tentativo precedente ha fallito i test con questo errore:\n{feedback}\n" \
        if feedback else ""
    prompt = (
        "Sei un worker di coding locale e gratuito. Risolvi SOLO questo obiettivo, "
        "senza aggiungere funzionalita' non richieste:\n"
        f"Obiettivo: {objective}\n\n"
        "File attualmente disponibili (path -> contenuto):\n"
        f"{current}\n"
        f"{feedback_block}\n"
        "Rispondi SOLO con un oggetto JSON {\"files\": {\"<path>\": \"<contenuto completo "
        "nuovo del file>\"}} - SOLO per i path gia' elencati sopra, mai path nuovi, mai testo "
        "fuori dal JSON.")
    call = ollama_worker.call_local_model(prompt, model=model, timeout=timeout, json_mode=True)
    if not call["success"]:
        waiting = ollama_worker.is_admission_denial(call.get("error"))
        return {"attempted": True, "success": False, "changed_files": {},
               "admission": "WAIT" if waiting else None,
               "reason": call.get("error") or "chiamata locale fallita"}

    parsed = ollama_worker.try_parse_json(call["response_text"])
    if not isinstance(parsed, dict) or not isinstance(parsed.get("files"), dict):
        return {"attempted": True, "success": False, "changed_files": {},
               "reason": "risposta locale non e' JSON nella forma attesa"}

    files = parsed["files"]
    if not files or any(path not in target_paths for path in files):
        return {"attempted": True, "success": False, "changed_files": {},
               "reason": "il modello ha proposto path fuori dall'allowlist o nessun file"}

    for path, content in files.items():
        workspace.write(path, content)
    return {"attempted": True, "success": True, "changed_files": files, "reason": "OK"}


def try_free_online(objective, workspace, target_paths):
    """Tier 3: provider online gratuito/economico. Nessun connector reale
    e' configurato in questo repo oggi (stesso principio di honesty-first
    gia' applicato a Claude/Codex/ChatGPT in #0008 e a Groq - 'evaluation
    only, non production' secondo NEXUS_GROQ_LIVE_EVALUATION_ADAPTER_V1) -
    MAI simulare una chiamata che non esiste."""
    return {"attempted": False, "success": False, "changed_files": {},
           "reason": "FREE_ONLINE non configurato per l'esecuzione di produzione in questo "
                    "repo (NEXUS_GROQ_LIVE_EVALUATION_ADAPTER_V1 e' evaluation-only) - "
                    "nessuna chiamata di rete effettuata"}

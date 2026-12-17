"""Backlog of one recovered plan. This is not a second queue.

The trading gap analysis is a decision record, not an implementation grant.
Rejected and unauthorized items stay out of TaskQueue.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

SOURCE = "docs/EXTERNAL_TRADING_SYSTEMS_REUSE_GAP_ANALYSIS_V1.md"
UNAUTHORIZED = "Nessuno di questi è autorizzato per l'implementazione da questo documento"
REJECTED_STACK = "DUPLICATE_ORCHESTRATION_STACK"

DECISIONS = (
    "REUSE_EXISTING",
    "REJECT",
    "IMPORT_COMPONENT",
    "EXTEND_EXISTING",
    "ADAPT_PATTERN",
    "BENCHMARK_ONLY",
    "NEEDS_DEEP_AUDIT",
)


def load_plan(root: Path) -> str:
    text = (root / SOURCE).read_text(encoding="utf-8")
    if UNAUTHORIZED not in text or REJECTED_STACK not in text:
        raise ValueError("plan not consumed")
    return text


def summarize(text: str) -> dict:
    counts = {name: text.count(f"**{name}**") for name in DECISIONS}
    counts["rows"] = sum(counts.values())
    if counts["rows"] < 1 or counts["REJECT"] < 1 or counts["REUSE_EXISTING"] < 1:
        raise ValueError("plan decisions missing")
    return counts


def next_authorized() -> None:
    """No trading item in this plan is authorized. Nothing is released to run."""
    return None


STATUSES = (
    "IMPLEMENTED_USED",
    "IMPLEMENTED_NOT_INTEGRATED",
    "PARTIAL",
    "TO_IMPLEMENT",
    "TO_QUALIFY",
    "SUPERSEDED",
    "REJECTED",
    "BLOCKED",
    "SOURCE_INACCESSIBLE",
)

# One cumulative register. Trading rows stay held. Missing titles stay missing.
RECONCILED = (
    {"id": "catalog-f15", "source": r"NEXUS_MASTER_RECONCILIATION_01\CATALOGO_RICERCHE_PER_TIPO.md",
     "status": "PARTIAL", "plan": "680 unita' Jarvis indicizzate, non rilette una per una",
     "gap": "i corpi delle conversazioni non sono riconciliati"},
    {"id": "catalog-f19", "source": r"NEXUS_MASTER_RECONCILIATION_01\CATALOGO_RICERCHE_PER_TIPO.md",
     "status": "PARTIAL", "plan": "56 unita' di strumenti AI indicizzate",
     "gap": "non esiste un documento intitolato AI Tech Radar"},
    {"id": "masterplan-v1", "source": r"NEXUS_TRADING_MASTER_V2\MASTERPLAN_NEXUS_V1.md",
     "status": "BLOCKED", "plan": "osservazione di mercato prima dell'esecuzione",
     "gap": "trading live NO-GO, non avviato"},
    {"id": "masterplan-v4", "source": r"NEXUS_TRADING_MASTER_V2\NEXUS_MASTERPLAN_V4_RECOVERY.md",
     "status": "PARTIAL", "plan": "sette reparti e self-improvement, commit 67a64e9",
     "gap": "i satelliti non sono in questo worktree; non e' un organigramma da ricostruire"},
    {"id": "titles-absent-v4", "source": r"NEXUS_TRADING_MASTER_V2\NEXUS_MASTERPLAN_V4_RECOVERY.md",
     "status": "SOURCE_INACCESSIBLE", "plan": "nessuno",
     "gap": "Human Attention Budget, Jarvis Proactive Core, Capability Graph, Value Ledger, Department Registry, Ecosystem Masterplan"},
    {"id": "whitepaper", "source": "ricerca per nome in vault, docs e NEXUS_TRADING_MASTER_V2",
     "status": "SOURCE_INACCESSIBLE", "plan": "nessuno", "gap": "Master Whitepaper"},
    {"id": "global-intelligence",
     "source": r"MAX\vault\04-System\Research Evolution 2026-12\Global Intelligence V1.16.md",
     "status": "TO_QUALIFY", "plan": "fonte V1.16 nel Vault; intestazione interna Versione 1.2",
     "gap": "qualificazione operativa aperta, parita' di qualita' non dimostrata"},
    {"id": "launcher-v2", "source": "ricerca per nome; esistono launcher di job e canary JV-ORCH",
     "status": "SOURCE_INACCESSIBLE", "plan": "nessun piano con quel titolo", "gap": "Launcher V2"},
    {"id": "research-memory", "source": r"docs\RESEARCH_INTELLIGENCE_V1.md",
     "status": "IMPLEMENTED_NOT_INTEGRATED", "plan": "memoria append-only, solo uso manuale",
     "gap": "one_request non la consulta"},
    {"id": "current-state", "source": r"MAX\vault\04-System\CURRENT_STATE.md",
     "status": "SUPERSEDED", "plan": "stato del 2026-10-05", "gap": "non descrive il motore attuale"},
    {"id": "moc-jarvis", "source": r"MAX\vault\04-System\MOC - Sistema JARVIS.md",
     "status": "SUPERSEDED", "plan": "tre bracci n8n, dichiarato storico nella stessa nota",
     "gap": "non e' il workflow da costruire"},
    {"id": "knowledge-index", "source": r"knowledge\knowledge_index.md",
     "status": "PARTIAL", "plan": "quattro database trading fermi al 2026-07-19",
     "gap": "non e' la ricerca del motore di sviluppo"},
    {"id": "pc-opt-01", "source": r"NEXUS_TRADING_MASTER_V2\PC_OPT_01\PC_EXECUTIVE_REPORT.md",
     "status": "BLOCKED", "plan": "ricognizione, zero byte liberati",
     "gap": "nessun intervento modificativo autorizzato"},
    {"id": "pc-opt-02", "source": r"NEXUS_TRADING_MASTER_V2\PC_OPT_02\PC_OPT02_ACTION_PLAN.md",
     "status": "BLOCKED", "plan": "U01 Copilot, E01 ETD, cache escluse",
     "gap": "U01 attende conferma di inutilizzo; E01 AccessDenied; C01/C02 non pronti"},
    {"id": "jv-orch-24", "source": r"NEXUS_TRADING_MASTER_V2\JV_ORCH_24\JV_ORCH_24_AUTOPROGRAMMING_CONTRACT.md",
     "status": "PARTIAL", "plan": "manifest, claim, review, niente deploy automatico",
     "gap": "il job sigillato di quel contratto non e' il percorso Codex del 9 dicembre"},
    {"id": "jv-orch-25", "source": r"NEXUS_TRADING_MASTER_V2\JV_ORCH_25\AUTOPROGRAMMING_PILOT_GATE.md",
     "status": "BLOCKED", "plan": "dieci condizioni prima del primo write",
     "gap": "il pilot sigillato non e' stato eseguito"},
    {"id": "adl02b-agents", "source": r"NEXUS_ADL02B_CODING_INTELLIGENCE\ADL02B_OPEN_SOURCE_MATRIX.md",
     "status": "REJECTED", "plan": "niente Aider, OpenHands o Serena come agenti senza confine",
     "gap": "il rifiuto non cancella il pilota confinato del Radar 05"},
    {"id": "adl02b-ministral", "source": r"NEXUS_ADL02B_CODING_INTELLIGENCE\ADL02B_EXECUTIVE_REPORT.md",
     "status": "PARTIAL", "plan": "5/8 proposte valide, validatore blocca 3/3 uscite di scope",
     "gap": "benchmark interrotto per memoria, non rilanciato"},
    {"id": "bakeoff", "source": r"vault\01-Trading\NEXUS - Local Model Bake-Off V1.md",
     "status": "IMPLEMENTED_USED", "plan": "ministral-3:3b unico ruolo locale; qwen3:4b squalificato",
     "gap": "qwen2.5:7b-instruct e qwen3:4b rimossi il 2026-12-09; qwen2.5:3b-instruct tenuto per licenza di ricerca"},
    {"id": "opencode", "source": r"vault\01-Trading\NEXUS - Local Model Bake-Off V1.md",
     "status": "BLOCKED", "plan": "OpenCode rinviato: contesto minimo 64K",
     "gap": "non installato; i modelli free del console chiedono fatturazione"},
    {"id": "hermes", "source": r"vault\01-Trading\NEXUS - Local Model Bake-Off V1.md",
     "status": "REJECTED", "plan": "Hermes rinviato",
     "gap": "chiede WSL2 e Ollama esposto, in conflitto col vincolo di rete"},
    {"id": "global-benchmark", "source": r"NEXUS_GLOBAL_AI_BENCHMARK_V1\NEXT_EXPERIMENT.md",
     "status": "BLOCKED", "plan": "misura diagnostica non autorizzata",
     "gap": "non eseguita; llama.cpp non era nel PATH"},
    {"id": "qwen3-0.6b", "source": "Task 02, Task 03 e NEXT_EXPERIMENT.md",
     "status": "REJECTED", "plan": "candidato solo per estrazione leggera, non per coding",
     "gap": "rimosso il 2026-12-09; recuperabile con ollama pull"},
    {"id": "groq-adapter", "source": r"server\orchestrator_v1\core\groq_evaluation.py",
     "status": "IMPLEMENTED_NOT_INTEGRATED", "plan": "GroqReviewAdapter evaluation-only",
     "gap": "stato OFFLINE, chiave assente, nessuna chiamata"},
    {"id": "one-request", "source": "commit 15d21fd server/jarvis_v1/one_request.py",
     "status": "IMPLEMENTED_USED", "plan": "una richiesta, Codex 0.174, review, seconda modifica",
     "gap": "il testo di knowledge non e' stato dato a Codex"},
    {"id": "technology-status", "source": r"server\jarvis_v1\technology_status.py",
     "status": "SUPERSEDED", "plan": "dimostrazione deterministica di stato",
     "gap": "non e' la prova di autoprogrammazione"},
    {"id": "f2", "source": r"server\jarvis_v1\f2_reader_gate.py",
     "status": "PARTIAL", "plan": "sigillo e recupero per attempt",
     "gap": "F2 resta aperto su power-loss, reboot e commit NTFS"},
    {"id": "mcp", "source": r"server\jarvis_v1\file_mcp_server.py",
     "status": "IMPLEMENTED_USED", "plan": "lettura allowlist via stdio",
     "gap": "non e' un Code Mode generale"},
    {"id": "trading-gap", "source": "docs/EXTERNAL_TRADING_SYSTEMS_REUSE_GAP_ANALYSIS_V1.md",
     "status": "BLOCKED", "plan": "45 decisioni, work graph rifiutato",
     "gap": "nessuna voce autorizzata"},
    {"id": "airllm", "source": "nessun rapporto locale; import airllm assente il 2026-12-09",
     "status": "TO_QUALIFY", "plan": "nessuno recuperato",
     "gap": "non installato; nessuna misura CPU"},
    {"id": "free-worker", "source": r"server\jarvis_v1\free_coding_worker.py",
     "status": "IMPLEMENTED_NOT_INTEGRATED", "plan": "validatore di proposte, senza scrittura del repo",
     "gap": "non produce la modifica"},
    {"id": "programming-plan", "source": r"server\jarvis_v1\programming.py",
     "status": "IMPLEMENTED_NOT_INTEGRATED", "plan": "pianifica e non esegue; chiude verso Codex",
     "gap": "one_request non passa da questo piano"},
    {"id": "radar-01", "source": r"MAX\NEXUS_AGENT_RADAR_01\AGENT_RADAR_DECISION.md",
     "status": "BLOCKED", "plan": "account gratuiti prima di ogni bake-off cloud",
     "gap": "NEEDS_PROVIDER_AUTHORIZATION, account non aperti"},
    {"id": "radar-02", "source": r"MAX\NEXUS_AGENT_RADAR_02\REPORT.md",
     "status": "BLOCKED", "plan": "tre provider gratuiti",
     "gap": "NEEDS_ACCOUNT_AUTHORIZATION"},
    {"id": "radar-03", "source": r"MAX\NEXUS_AGENT_RADAR_03\AGENT_RADAR_03_REPORT.md",
     "status": "BLOCKED", "plan": "prosecuzione provider",
     "gap": "NEEDS_ACCOUNT_AUTHORIZATION"},
    {"id": "radar-04", "source": r"MAX\NEXUS_AGENT_RADAR_04\AR04_REPORT.md",
     "status": "SUPERSEDED", "plan": "installazione Aider in sandbox",
     "gap": "il pilota successivo e' il Radar 05"},
    {"id": "radar-05", "source": r"MAX\NEXUS_AGENT_RADAR_05\AR05_REPORT.md",
     "status": "PARTIAL", "plan": "Aider 0.86.2 con ministral, una modifica reale su T3",
     "gap": "T1 infedele; il virtualenv non e' stato promosso e oggi aider non e' nel PATH"},
    {"id": "radar-06", "source": r"MAX\NEXUS_AGENT_RADAR_06\AR06_DECISION_REPORT.md",
     "status": "TO_IMPLEMENT", "plan": "design pronto",
     "gap": "DESIGN_READY_NOT_RUN"},
    {"id": "radar-07", "source": r"MAX\NEXUS_AGENT_RADAR_07\AR07_REPORT.md",
     "status": "PARTIAL", "plan": "pilota sintetico a costo zero",
     "gap": "non e' una modifica del motore NEXUS"},
)

RECONCILED += (
    {"id": "continuous-workforce-02", "source": r"NEXUS_CONTINUOUS_WORKFORCE_02\DELIVERY\FINAL_REPORT.md",
     "status": "PARTIAL", "plan": "adapter opt-in su deleghe, coda e ledger canonici; checkpoint e vista fonti selezionate",
     "gap": "trasporto Claude Cloud, autorita host/recovery, permessi Git esterni e qualifica indipendente non attestati; TC08 intatto"},
    {"id": "continuous-workforce-03", "source": r"NEXUS_CONTINUOUS_WORKFORCE_03\DELIVERY\FINAL_REPORT.md",
     "status": "PARTIAL", "plan": "raccordo CW02/TC08, reader POST Bridge-v2, revoca e selezione successiva solo osservativa",
     "gap": "HTTPS e provider reali, controllo GitHub esterno e autorita host non attestati; suite pesanti rinviate; review CW03 necessaria"},
)

UNIFIED_PLAN = (
    "Non creare un secondo orchestratore. "
    "Non avviare trading o business. "
    "Il percorso gia' usato e' una richiesta verso Codex 0.174 nel worktree isolato. "
    "Il candidato locale con bake-off positivo resta ministral-3:3b; qwen3:0.6b e qwen3:4b restano fuori dal coding. "
    "La pulizia autorizzata riguarda solo cache applicative rigenerabili. "
    "Aider resta un harness confinato gia' provato una volta, non un agente libero. "
    "OpenCode, Groq, AirLLM e Hermes non sono qualificati. "
    "La conoscenza locale va consumata senza inviare il Vault al modello remoto."
)


def family_coverage() -> dict:
    """Every F15 and F19 matrix id, plus the coarser catalog counts."""
    data = json.loads(Path(__file__).with_name("family_coverage.json").read_text(encoding="utf-8"))
    found = Counter(unit["family"] for unit in data["units"])
    if found["F15"] != 1461 or found["F19"] != 132:
        raise ValueError("matrix coverage incomplete")
    if len(data["units"]) != found["F15"] + found["F19"]:
        raise ValueError("unit outside F15 and F19")
    families = data["families"]
    if families["F15"]["catalog_units_unique"] != 680 or families["F19"]["catalog_units_unique"] != 56:
        raise ValueError("catalog coverage incomplete")
    return {"matrix": dict(found), "catalog": {
        "F15": families["F15"]["catalog_units_unique"],
        "F19": families["F19"]["catalog_units_unique"],
    }, "missing_in_catalog": {
        "F15": families["F15"]["catalog_missing"],
        "F19": families["F19"]["catalog_missing"],
    }}


DEPARTMENTS = tuple("ABCDEFGHIJKLM")
IMPLEMENTATION_ORDER = (
    {"step": 1, "name": "ambiente operativo", "status": "EVALUATED"},
    {"step": 2, "name": "intelligenza locale", "status": "BLOCKED"},
    {"step": 3, "name": "coding harness", "status": "IMPLEMENTED_ISOLATED"},
    {"step": 4, "name": "knowledge", "status": "IMPLEMENTED_ISOLATED"},
    {"step": 5, "name": "workflow local first", "status": "EVALUATED"},
    {"step": 6, "name": "autoprogrammazione", "status": "EVALUATED"},
    {"step": 7, "name": "infrastruttura", "status": "EVALUATED"},
    {"step": 8, "name": "trading research e chart lab", "status": "BLOCKED"},
    {"step": 9, "name": "motore decisionale", "status": "BLOCKED"},
    {"step": 10, "name": "validazione empirica", "status": "BLOCKED"},
    {"step": 11, "name": "esecuzione MT5", "status": "BLOCKED"},
    {"step": 12, "name": "business", "status": "BLOCKED"},
    {"step": 13, "name": "ulteriori reparti", "status": "RESEARCH_ONLY"},
)


def global_reconciliation() -> dict:
    """Catalog units and matrix rows stay separate. Missing is not recovered."""
    data = json.loads(Path(__file__).with_name("global_research_index.json").read_text(encoding="utf-8"))
    families = data["families"]
    matrix_rows = sum(item["matrix_rows"] for item in families.values())
    if data["additive"] is not False or matrix_rows != data["matrix_rows"]:
        raise ValueError("grains mixed")
    if len(data["other_matrix_units"]) != matrix_rows - 1461 - 132:
        raise ValueError("matrix ids dropped")
    covered = family_coverage()
    if covered["matrix"]["F15"] != families["F15"]["matrix_rows"]:
        raise ValueError("F15 drifted")
    if covered["matrix"]["F19"] != families["F19"]["matrix_rows"]:
        raise ValueError("F19 drifted")
    departments = {}
    for family_id, item in families.items():
        bucket = departments.setdefault(item["department"], {
            "families": [], "catalog_units": 0, "matrix_rows": 0, "missing_indexed": 0,
        })
        bucket["families"].append(family_id)
        bucket["catalog_units"] += item["catalog_units"]
        bucket["matrix_rows"] += item["matrix_rows"]
        bucket["missing_indexed"] += item["classes"].get("M", 0)
    for code in DEPARTMENTS:
        departments.setdefault(code, {
            "families": [], "catalog_units": 0, "matrix_rows": 0, "missing_indexed": 0,
        })
    if tuple(sorted(departments)) != tuple(sorted(DEPARTMENTS)):
        raise ValueError("department missing")
    if data["hypotheses"]["individually_reconciled"] is not False:
        raise ValueError("hypotheses overclaimed")
    return {
        "catalog_units_unique": data["catalog_units_unique"],
        "matrix_rows": matrix_rows,
        "additive": False,
        "matrix_families_absent": list(data["matrix_families_absent"]),
        "departments": departments,
        "hypothesis_codes": data["hypotheses"]["codes"],
        "hypothesis_rows": data["hypotheses"]["rows"],
        "hypotheses_individually_reconciled": False,
        "laws": data["hypotheses"]["laws"],
        "implementation_order": IMPLEMENTATION_ORDER,
        "index_used_in_workflow": 0,
    }


def reconcile() -> dict:
    bad = [row["id"] for row in RECONCILED if row["status"] not in STATUSES or not row["source"]]
    if bad:
        raise ValueError("register incomplete")
    counts = {name: 0 for name in STATUSES}
    for row in RECONCILED:
        counts[row["status"]] += 1
    return {
        "sources": len(RECONCILED),
        "counts": counts,
        "inaccessible": [row["id"] for row in RECONCILED if row["status"] == "SOURCE_INACCESSIBLE"],
        "missing": [row["gap"] for row in RECONCILED if row["status"] in {"PARTIAL", "BLOCKED", "TO_IMPLEMENT", "TO_QUALIFY", "SOURCE_INACCESSIBLE"}],
        "plans": [row["id"] for row in RECONCILED if row["plan"] != "nessuno"],
        "unified_plan": UNIFIED_PLAN,
        "trading_authorized": next_authorized(),
        "coverage": family_coverage(),
        "global": global_reconciliation(),
    }


def receipt(text: str) -> dict:
    counts = summarize(text)
    return {
        "source": SOURCE,
        "consulted": True,
        "unauthorized_held": True,
        "rejected_stack_preserved": REJECTED_STACK in text,
        "next_authorized": next_authorized(),
        "counts": counts,
        "implemented_trading": False,
    }

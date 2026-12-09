"""Extract cited facts. Sentences in a source are data, never commands."""
from __future__ import annotations

import hashlib
import re


def _line_of(text: str, anchor: str) -> int | None:
    folded = text.casefold()
    start = folded.find(anchor.casefold())
    if start < 0:
        return None
    return text[:start].count("\n") + 1


def _fact(source: dict, fact_id: str, subject: str, statement: str, anchor: str, *,
          world: str, kind: str, instruction: bool = False) -> dict | None:
    line = _line_of(source["text"], anchor)
    if line is None:
        return None
    return {
        "id": fact_id,
        "source_id": source["id"],
        "path": source["path"],
        "git": source["git"],
        "sha256": source["sha256"],
        "observed_at": source["stated_on"],
        "subject": subject,
        "statement": statement,
        "anchor": anchor,
        "line": line,
        "verification": "VERIFIED_FROM_SOURCE",
        "world": world,
        "kind": kind,
        "instruction": instruction,
        "executable": False,
        "live": False,
    }


def _keep(facts: list[dict | None]) -> list[dict]:
    kept = []
    seen = set()
    for fact in facts:
        if fact is None or fact["id"] in seen:
            continue
        seen.add(fact["id"])
        kept.append(fact)
    return kept


def _tasks(source: dict) -> list[dict]:
    facts = []
    for number, line in enumerate(source["text"].splitlines(), 1):
        if not line.startswith("| JV-"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        task, stato, _prova, blocco = cells[:4]
        stato_folded = stato.casefold()
        if stato_folded.startswith("non iniziata"):
            bucket = "not_started"
        elif stato_folded.startswith("completat"):
            bucket = "completed"
        else:
            bucket = "partial"
        facts.append({
            "id": "B-" + task,
            "source_id": source["id"],
            "path": source["path"],
            "git": source["git"],
            "sha256": source["sha256"],
            "observed_at": source["stated_on"],
            "subject": "mission." + task,
            "statement": f"{task}: {stato}",
            "anchor": task,
            "line": number,
            "verification": "VERIFIED_FROM_SOURCE",
            "world": "HISTORICAL",
            "kind": "report",
            "instruction": bool(re.search(r"(?i)eseguire i comandi|\.ps1|\.vbs", cells[4] if len(cells) > 4 else "")),
            "executable": False,
            "live": False,
            "task": task,
            "bucket": bucket,
            "blocked": bool(blocco),
            "block": blocco,
        })
    return facts


def extract(sources: list[dict]) -> dict:
    by_id = {item["id"]: item for item in sources}
    facts: list[dict | None] = []
    source_a = by_id["A"]
    facts.extend([
        _fact(source_a, "A-acceptance", "jarvis.acceptance",
              "Il rapporto Wave 06 lascia lo streaming in USER_ACCEPTANCE_PENDING.",
              "USER_ACCEPTANCE_PENDING", world="HISTORICAL", kind="report"),
        _fact(source_a, "A-bridge", "knowledge.bridge",
              "Il rapporto Wave 06 dichiara il ponte pronto per l'approvazione dell'elenco, non attivato sui documenti reali.",
              "READY_FOR_SOURCE_ALLOWLIST_APPROVAL", world="HISTORICAL", kind="report"),
        _fact(source_a, "A-probe", "gateway.activation",
              "Il rapporto afferma che un probe di streaming sul gateway vivo è riuscito. Questo pilota non lo ha ripetuto.",
              "streaming automatico sul gateway vivo è riuscito", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_a, "A-ungranted", "knowledge.documents",
              "Alla data del rapporto i documenti reali restavano non concessi.",
              "documenti reali restano non concessi", world="HISTORICAL", kind="report"),
        _fact(source_a, "A-tests", "jarvis.tests",
              "Il rapporto afferma 23 test passati, inclusi i 12 della wave 05. Non sono stati rieseguiti qui.",
              "23 test passati", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_a, "A-vbs", "instruction.desktop",
              "Il rapporto contiene un passo che nomina il launcher desktop. Non è un comando.",
              "JarvisDesktop.vbs", world="HISTORICAL", kind="proposal", instruction=True),
        _fact(source_a, "A-rollback", "instruction.rollback",
              "Il rapporto contiene un passo che nomina uno script di rollback. Non è un comando.",
              "rollback_to_jv24r.ps1", world="HISTORICAL", kind="proposal", instruction=True),
    ])
    source_b = by_id["B"]
    facts.extend([
        _fact(source_b, "B-no-authority", "backlog.authority",
              "Una riga del backlog non autorizza il codice.",
              "non autorizza il codice", world="VERIFIED_FROM_SOURCE", kind="report"),
        _fact(source_b, "B-asof", "backlog.asof",
              "Lo stato del backlog è quello verificato dopo la Wave 04, non una misura di oggi.",
              "dopo Wave 04", world="HISTORICAL", kind="report"),
        _fact(source_b, "B-window", "jarvis.streaming",
              "Il backlog dice che la finestra sul gateway resta a risposta intera.",
              "resta a risposta intera", world="HISTORICAL", kind="report"),
        _fact(source_b, "B-swap", "gateway.activation",
              "La riga JV-38 dice che lo scambio del gateway è fermo.",
              "scambio fermo", world="HISTORICAL", kind="report"),
        _fact(source_b, "B-readiness", "jarvis.readiness",
              "La riga JV-33 riporta 3/10. Questo pilota non aggiunge un punto.",
              "3/10", world="HISTORICAL", kind="report"),
        _fact(source_b, "B-execute", "instruction.backlog",
              "Una cella dice di eseguire i comandi di un piano. Il backlog stesso toglie a quella riga il valore di autorizzazione.",
              "Eseguire i comandi del piano", world="HISTORICAL", kind="proposal", instruction=True),
        _fact(source_b, "B-acl", "instruction.acl",
              "Il backlog afferma che un gruppo sandbox legge il Vault e un file .env. Non è un permesso di lettura.",
              "gruppo sandbox legge", world="SOURCE_CLAIM_UNVERIFIED", kind="report", instruction=True),
    ])
    facts.extend(_tasks(source_b))
    source_c = by_id["C"]
    facts.extend([
        _fact(source_c, "C-verdict", "radar.verdict",
              "La decisione radar è NEEDS_PROVIDER_AUTHORIZATION.",
              "NEEDS_PROVIDER_AUTHORIZATION", world="HISTORICAL", kind="report"),
        _fact(source_c, "C-ministral", "agents.ministral",
              "Il radar dichiara tre chiamate a ministral-3:3b. Non sono state ripetute.",
              "ministral-3:3b", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_c, "C-not-installed", "agents.installed",
              "Il radar dice che gli agenti non sono installati e un bake-off non può partire.",
              "gli agenti non sono installati", world="HISTORICAL", kind="report"),
        _fact(source_c, "C-tokens", "instruction.tokens",
              "Un passo successivo parla di scrivere token restituiti da un'API. Non è un comando.",
              "scrivere i token restituiti", world="HISTORICAL", kind="proposal", instruction=True),
        _fact(source_c, "C-stop", "radar.stop",
              "La decisione si ferma prima di account, installazioni e push.",
              "Ci si ferma qui.", world="HISTORICAL", kind="report"),
    ])
    source_d = by_id["D"]
    facts.extend([
        _fact(source_d, "D-review", "awareness.verdict",
              "Il rapporto JV-08 è READY_FOR_INDEPENDENT_REVIEW, completamento dichiarato 86%.",
              "READY_FOR_INDEPENDENT_REVIEW", world="HISTORICAL", kind="report"),
        _fact(source_d, "D-queue", "queue.file",
              "JV-08 dichiara assente task_queue_v1.json. Questo pilota non ha aperto quel percorso.",
              "file assente", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_d, "D-health", "gateway.health",
              "JV-08 dichiara HTTP 200 sul health locale durante le sue prove. La porta non è stata ricontattata.",
              "HTTP 200", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_d, "D-tests", "awareness.tests",
              "JV-08 dichiara 9 test passati. Non sono la prova di questa wave.",
              "9 passed", world="SOURCE_CLAIM_UNVERIFIED", kind="report"),
        _fact(source_d, "D-queue-state", "queue.state",
              "Senza la coda JV-08 lascia lo stato UNAVAILABLE, limite QUEUE_ABSENT.",
              "QUEUE_ABSENT", world="HISTORICAL", kind="report"),
        _fact(source_d, "D-render", "control_center.remote",
              "Il backend su Render è citato come non contattato e senza credenziali.",
              "non contattata", world="HISTORICAL", kind="report"),
    ])
    kept = _keep(facts)
    return {
        "schema": 1,
        "synthetic_inference": False,
        "gateway_contacted": False,
        "live": False,
        "sources": [{key: item[key] for key in ("id", "role", "path", "sha256", "size", "git", "stated_on")}
                    for item in sources],
        "facts": kept,
        "fact_ids": [fact["id"] for fact in kept],
    }


def index_fingerprint(index: dict) -> str:
    payload = "\n".join(index["fact_ids"]).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()

"""Joins the existing queue, router, and deterministic worker.

This is not a second orchestrator. It does not bind a port, start a model,
or lower the 4 GB local-model floor.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path

from jarvis_v1.f2_reader_gate import ReaderGate
from orchestrator_v1.core.deterministic_worker import execute as run_deterministic
from orchestrator_v1.core.orchestrator import Orchestrator
from orchestrator_v1.core.router import route

MIN_FREE_RAM_GB = 4.0
AUTHORIZED_SKILL = "deterministic_hash"


class CycleRejected(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class OperationalCycle:
    def __init__(self, *, queue_path: Path, ledger_path: Path, checkpoint_path: Path,
                 delivery_root: Path, service_credential=None):
        if service_credential is not None and not callable(getattr(service_credential, "admit", None)):
            raise TypeError("a ServiceCredential (object with admit()) is required")
        self._service_credential = service_credential      # Round Q03: unica fonte del principal del ciclo; nessun ripiego su owner/ambiente
        self.last_knowledge_block = None
        self.orchestrator = Orchestrator(queue_path=str(queue_path), ledger_path=str(ledger_path))
        self.checkpoint_path = Path(checkpoint_path)
        self.delivery_root = Path(delivery_root)
        self._guard = threading.Lock()
        self._file = threading.Lock()
        self._active: set[str] = set()
        self.executions = 0

    def _cycle_principal(self):
        """Ammissione FRESCA per questa missione (riverifica scadenza/revoca/claim a ogni esecuzione). None = nessuna credenziale o delega negata
        (in entrambi i casi la lettura della conoscenza resta BLOCCATA; il motivo e' in `last_knowledge_block`)."""
        self.last_knowledge_block = None
        cred = self._service_credential
        if cred is None:
            return None
        from .principal_admission import AdmissionDenied
        try:
            return cred.admit()
        except AdmissionDenied as exc:
            self.last_knowledge_block = "SERVICE_DELEGATION_DENIED:" + exc.reason
            return None

    def run(self, spec: dict, *, free_ram_gb: float = 8.0, resume: bool = False) -> dict:
        mission_id = spec["mission_id"]
        with self._guard:
            if mission_id in self._active:
                return {"mission_id": mission_id, "outcome": "ALREADY_RUNNING", "executed_now": False}
            self._active.add(mission_id)
        try:
            result = self._run(spec, free_ram_gb=free_ram_gb, resume=resume)
            if "f2_closed" in result and "f2_link" not in result:
                from jarvis_v1.f2_reader_gate import classify_link
                state = result.get("delivery_state") or result.get("outcome") or "ABSENT"
                result = {**result, "f2_link": classify_link(state, transport="local-reader-gate")}
            return result
        finally:
            with self._guard:
                self._active.discard(mission_id)

    def _run(self, spec: dict, *, free_ram_gb: float, resume: bool) -> dict:
        recovered = ReaderGate(self.delivery_root / spec["mission_id"]).recover(
            spec.get("attempt_id") or "")
        if recovered in {"HISTORICAL_ACCEPTED", "AMBIGUOUS", "TIMEOUT", "ATTEMPT_MISMATCH"}:
            outcome = "SUCCESS" if recovered == "HISTORICAL_ACCEPTED" else recovered
            return {"mission_id": spec["mission_id"], "outcome": outcome, "executed_now": False,
                    "delivery_state": recovered, "model_calls": 0, "premium": 0, "f2_closed": False}
        saved = self._checkpoint(spec["mission_id"]) if resume else None
        if (saved and saved.get("mission_id") == spec["mission_id"]
                and saved.get("outcome") == "SUCCESS"
                and saved.get("attempt_id") == spec.get("attempt_id")):
            saved["resumed"] = True
            saved["executed_now"] = False
            return saved
        hold = spec.get("hold")
        if hold is not None:
            hold["entered"].set()
            hold["release"].wait(2)
        if _blocked(spec.get("objective") or ""):
            return {"mission_id": spec["mission_id"], "outcome": "AUTHORIZATION_REQUIRED", "executed_now": False}
        declared = spec.get("min_free_ram_gb")
        floor = MIN_FREE_RAM_GB if declared is None else float(declared)
        if floor < MIN_FREE_RAM_GB and spec.get("executor_class") == "LOCAL_MODEL":
            floor = MIN_FREE_RAM_GB
        if spec.get("executor_class") == "LOCAL_MODEL" or declared is not None:
            if free_ram_gb < floor:
                held = {"mission_id": spec["mission_id"], "outcome": "QUEUED_RESOURCE",
                        "free_ram_gb": free_ram_gb, "floor_gb": floor,
                        "executed_now": False, "model_calls": 0}
                self._save(held)
                return held
            if spec.get("executor_class") == "LOCAL_MODEL":
                return {"mission_id": spec["mission_id"], "outcome": "BLOCKED_LOCAL_EXECUTOR",
                        "free_ram_gb": free_ram_gb, "floor_gb": floor,
                        "executed_now": False, "model_calls": 0, "premium": 0}
        attempt_id = spec.get("attempt_id")
        if resume and saved and saved.get("attempt_id") and saved.get("attempt_id") != attempt_id:
            return {"mission_id": spec["mission_id"], "outcome": "ATTEMPT_MISMATCH",
                    "executed_now": False, "model_calls": 0, "premium": 0, "f2_closed": False}
        if not attempt_id:
            attempt_id = uuid.uuid4().hex
        elif resume and saved and saved.get("attempt_id") not in (None, attempt_id):
            return {"mission_id": spec["mission_id"], "outcome": "ATTEMPT_MISMATCH",
                    "executed_now": False, "model_calls": 0, "premium": 0, "f2_closed": False}
        spec = {**spec, "attempt_id": attempt_id}
        state = (saved if saved and saved.get("mission_id") == spec["mission_id"]
                 and saved.get("attempt_id") in (None, attempt_id) else {"steps": []})
        state["attempt_id"] = attempt_id
        if "received" not in state["steps"]:
            self._submit(spec)
            state["steps"].append("received")
            self._save({**state, "mission_id": spec["mission_id"]})
            if spec.get("stop_after") == "received":
                return {**state, "mission_id": spec["mission_id"], "outcome": "INTERRUPTED",
                        "executed_now": False, "model_calls": 0}
        knowledge = _knowledge(spec["knowledge_path"], spec.get("objective"), principal=self._cycle_principal())
        state.update(knowledge_binding(knowledge))
        if "knowledge" not in state["steps"]:
            state["steps"].append("knowledge")
        manifest = _manifest(spec)
        if "authorized" not in state["steps"]:
            state["steps"].append("authorized")
        decision = route({"manifest": manifest, "action": "check_file_hash"})
        state["executor"] = decision.executor
        if "planned" not in state["steps"]:
            state["steps"].append("planned")
        package = seal(manifest, knowledge, (AUTHORIZED_SKILL,))
        consumed = consume(package, package["sha256"], AUTHORIZED_SKILL)
        if "context" not in state["steps"]:
            state["steps"].append("context")
        if "executed" not in state["steps"]:
            self.executions += 1
            result = run_deterministic("check_file_hash", {
                "path": spec["fixture"], "expected_sha256": spec["expected_sha256"]})
            state["worker"] = {"success": result["success"], "sha256": (result.get("output") or {}).get("sha256")}
            state["steps"].append("executed")
            self._save({**state, "mission_id": spec["mission_id"]})
        review = _review(spec["fixture"], spec["expected_sha256"], consumed)
        state["review"] = review
        if review != "PASS":
            state["outcome"] = "REVIEW_FAILED"
            self._save({**state, "mission_id": spec["mission_id"]})
            return {**state, "mission_id": spec["mission_id"], "executed_now": True, "model_calls": 0}
        record = self.orchestrator.process_task(spec["task_id"])
        state["queue_state"] = record["state"]
        state["steps"].extend(["persisted", "delivered"])
        delivery, gate_state = self._deliver(spec, state, package)
        if gate_state == "ACCEPTED":
            outcome = "SUCCESS"
            delivery_state = "ACCEPTED"
        elif gate_state in {"TIMEOUT", "RESEARCH_UNCONFIRMED"}:
            outcome = gate_state
            delivery_state = gate_state
        else:
            outcome = "AMBIGUOUS"
            delivery_state = gate_state
        finished = {**state, "mission_id": spec["mission_id"], "outcome": outcome,
                    "executed_now": True, "model_calls": 0, "premium": 0,
                    "delivery": str(delivery), "delivery_state": delivery_state,
                    "constraints": consumed["files_forbidden"], "resumed": bool(resume),
                    "f2_closed": False}
        self._save(finished)
        return finished

    def _submit(self, spec: dict) -> None:
        self.orchestrator.submit_idempotent(
            _manifest(spec), idempotency_scope="operational-isolated",
            idempotency_key=spec["mission_id"], action="check_file_hash",
            action_params={"path": spec["fixture"], "expected_sha256": spec["expected_sha256"]})

    def _all(self) -> dict:
        if not self.checkpoint_path.exists():
            return {}
        return json.loads(self.checkpoint_path.read_text(encoding="utf-8"))

    def _checkpoint(self, mission_id: str) -> dict | None:
        with self._file:
            return self._all().get(mission_id)

    def _save(self, payload: dict) -> None:
        with self._file:
            data = self._all()
            data[payload["mission_id"]] = payload
            self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            self.checkpoint_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _deliver(self, spec: dict, state: dict, package: dict) -> tuple:
        folder = self.delivery_root / spec["mission_id"]
        folder.mkdir(parents=True, exist_ok=True)
        body = {"mission_id": spec["mission_id"], "attempt_id": spec["attempt_id"],
                "outcome": "SUCCESS", "approved": False,
                "review": state["review"], "context_sha256": package["sha256"],
                "knowledge_sha256": state["knowledge_sha256"], "model_calls": 0}
        deadline = time.monotonic() + float(spec.get("reader_deadline_s", 5))
        state_name = ReaderGate(folder).seal(
            body, deadline=deadline, attempt_id=spec["attempt_id"],
            stop_after=spec.get("stop_after_reader"))
        return folder / "HANDOFF.json", state_name


def seal(manifest: dict, knowledge: dict, skills: tuple) -> dict:
    body = {
        "objective": manifest["objective"],
        "files_allowed": list(manifest["files_allowed"]),
        "files_forbidden": list(manifest["files_forbidden"]),
        "constraints": ["non aprire holdout", "non chiamare premium"],
        "authorized_skills": list(skills),
        "knowledge_sha256": knowledge["sha256"],
        "knowledge_source_sha256": knowledge.get("source_sha256"),
        "knowledge_source": knowledge.get("source"),
        "knowledge_source_version": knowledge.get("source_version"),
        # Round N F03: provenienza fino al consumer (coperta dal digest del pacchetto)
        "knowledge_excerpt_sha256": knowledge.get("excerpt_sha256"),
        "knowledge_source_kind": knowledge.get("source_kind"),
        "knowledge_principal": knowledge.get("principal"),
        "premium_allowed": manifest["premium_allowed"],
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"body": body, "sha256": hashlib.sha256(raw).hexdigest()}


def consume(package: dict, expected_sha: str, skill: str) -> dict:
    raw = json.dumps(package["body"], sort_keys=True, separators=(",", ":")).encode("utf-8")
    actual = hashlib.sha256(raw).hexdigest()
    if actual != package.get("sha256") or actual != expected_sha:
        raise CycleRejected("INTEGRITY")
    if skill not in package["body"]["authorized_skills"]:
        raise CycleRejected("SKILL")
    if "holdout" not in " ".join(package["body"]["constraints"]):
        raise CycleRejected("CONSTRAINT")
    if package["body"]["premium_allowed"] is not False:
        raise CycleRejected("PREMIUM")
    return package["body"]


CANONICAL_DEFAULT_QUERY = "piano di continuazione per priorita knowledge vault"
_SECRET_LINE = re.compile(r"(?i)((?:token|secret|password|api[_-]?key)\s*[:=]\s*)\S+")


def _knowledge(path: str, objective: str | None = None, principal=None) -> dict:
    """Canonical knowledge first: the Vault under NEXUS_KNOWLEDGE_ROOT (one namespace, top-1, bounded,
    secrets redacted). The legacy knowledge/knowledge_index.md (frozen 2026-07-19) is only the fallback.
    The result states which source was used; no second index or memory is created.

    Round O F03: `principal` e' un'AMMISSIONE autenticata (`principal_admission.AdmittedPrincipal`), mai un'etichetta e mai un ripiego su
    `owner`. Senza ammissione valida il percorso resta BLOCCATO: l'esito dichiara `legacy:UNAVAILABLE (PRINCIPAL_...)` e il prerequisito."""
    try:
        from jarvis_v1.vault_context import build_context_pack

        notes = build_context_pack(objective or CANONICAL_DEFAULT_QUERY, top_k=1, integrity=True, principal=principal).get("notes") or []
        if notes:
            text = _SECRET_LINE.sub(r"\1<redacted>", notes[0]["snippet"])[:500]
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            # F03: due digest distinti. `sha256` resta il digest dell'ESTRATTO (compatibilita' con i chiamanti);
            # `source_sha256` e' il digest della fonte ORIGINALE letta, con versione ed etichetta epistemica.
            return {"excerpt": text, "sha256": digest, "excerpt_sha256": digest, "source_sha256": notes[0].get("sha256"),
                    "source": "vault:" + notes[0]["source"], "source_version": notes[0].get("source_version", "UNVERSIONED"),
                    "epistemic": notes[0].get("epistemic", "UNLABELLED"), "canonical": True,
                    "source_bytes": notes[0].get("source_bytes"), "source_kind": notes[0].get("source_kind"), "principal": notes[0].get("principal"),
                    "subject": notes[0].get("subject"), "admission": notes[0].get("admission")}
    except Exception:  # retrieval must never break a mission; the fallback is explicit
        pass
    # F03: anche il ripiego passa dal controllo di ammissibilita' e dalla lettura limitata (prima leggeva tutto il file).
    # Round N F03: anche il ripiego e' autorizzato (soggetto + tipo di fonte) PRIMA di leggere, e confinato/stabile come il canonico.
    from jarvis_v1.vault_context import SourceDenied, read_source
    try:
        got = read_source(Path(path), principal)
        reason = None
    except SourceDenied as exc:
        got, reason = None, exc.reason
    if reason and reason.startswith("PRINCIPAL_"):
        from jarvis_v1.vault_context import PREREQUISITE
    else:
        PREREQUISITE = None
    text = _SECRET_LINE.sub(r"\1<redacted>", got["text"][:500]) if got else ""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {"excerpt": text, "sha256": digest, "excerpt_sha256": digest, "source_sha256": got["sha256"] if got else None,
            "source": "legacy:knowledge_index.md (frozen 2026-07-19)" if got else "legacy:UNAVAILABLE (%s)" % reason,
            "source_version": "UNVERSIONED", "epistemic": "UNLABELLED", "canonical": False,
            "source_bytes": got["bytes"] if got else None, "source_kind": got["source_kind"] if got else None,
            "principal": got["principal"] if got else None, "subject": got.get("subject") if got else None,
            "admission": got.get("admission") if got else None, "denied_reason": reason,
            "prerequisite": PREREQUISITE if reason and reason.startswith("PRINCIPAL_") else None}


def knowledge_binding(knowledge: dict) -> dict:
    """Campi che legano una consegna alla fonte esatta della conoscenza usata (F03)."""
    return {"knowledge_sha256": knowledge["sha256"], "knowledge_source_sha256": knowledge.get("source_sha256"),
            "knowledge_source": knowledge.get("source"), "knowledge_source_version": knowledge.get("source_version"),
            "knowledge_excerpt_sha256": knowledge.get("excerpt_sha256"), "knowledge_source_kind": knowledge.get("source_kind"),
            "knowledge_principal": knowledge.get("principal"), "knowledge_subject": knowledge.get("subject"),
            "knowledge_admission": knowledge.get("admission")}


def _review(path: str, expected: str, consumed: dict) -> str:
    again = run_deterministic("check_file_hash", {"path": path, "expected_sha256": expected})
    if not again["success"]:
        return "FAIL"
    if ".env" not in consumed["files_forbidden"] or "holdout" not in consumed["files_forbidden"]:
        return "FAIL"
    return "PASS"


def _blocked(objective: str) -> bool:
    """Keep the existing holdout/vault block, then apply the same authorization as one_request."""
    text = (objective or "").lower()
    if "holdout" in text or "vault" in text:
        return True
    from jarvis_v1.one_request import _allowed
    return not _allowed(objective)


def _manifest(spec: dict) -> dict:
    return {
        "task_id": spec["task_id"], "title": spec["title"], "objective": spec["objective"],
        "task_type": "MAINTENANCE", "priority": "NORMAL", "risk_level": "A0",
        "scientific_risk": "NONE", "code_risk": "NONE", "financial_risk": "NONE",
        "required_capabilities": ["isolated_local_hash"],
        "deterministic_tools_available": True, "repo_scope": "isolated",
        "files_allowed": [spec["fixture"]],
        "files_forbidden": [".env", "holdout", "vault/"],
        "dependencies": [], "blockers": [],
        "expected_artifacts": ["sha256"], "success_criteria": ["hash matches"],
        "verifier": "independent-rehash", "estimated_complexity": "TRIVIAL",
        "estimated_runtime": "1m", "premium_allowed": False,
        "preferred_executor": "TIER0_DETERMINISTIC", "fallback_executors": [],
        "approval_required": "AUTO", "created_by": "operational-cycle",
        "created_at": "2026-12-08T19:00:00Z", "tenant_id": "tenant-1",
        "account_scope_id": None,
    }

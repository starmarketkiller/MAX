#!/usr/bin/env python3
"""NEXUS Orchestrator V1 Core - Task Queue (Fase 2 del task).

Persistenza: JSON locale (runtime_state/task_queue_v1.json) - un dict
task_id -> record. Le mutazioni pubbliche cooperanti sono serializzate per percorso locale
con IdentityLock e un RLock rientrante; i salvataggi usano replace atomico.
Non garantisce l'esecuzione exactly-once, il recupero multi-dispatcher,
ne' scrittori esterni che aggirano il contratto.

Ogni record incapsula un TASK_MANIFEST_V1 (contracts/task-manifest.schema.json,
validato) + stato di esecuzione (non parte dello schema del manifest, che
descrive SOLO l'intento del task, non il suo stato runtime - separazione
deliberata)."""
import json
import hashlib
import os
import sys
import threading
from contextlib import contextmanager
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
ORCH_DIR = os.path.dirname(CORE_DIR)
SERVER_DIR = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, SERVER_DIR)
from path_resolver import resolve_contracts_dir, resolve_project_root  # noqa: E402

ROOT = str(resolve_project_root(__file__))
RUNTIME_STATE_DIR = os.path.join(ORCH_DIR, "runtime_state")
CONTRACTS_DIR = str(resolve_contracts_dir(__file__))

sys.path.insert(0, ORCH_DIR)
from nxs_schema_validator import validate  # noqa: E402

with open(os.path.join(CONTRACTS_DIR, "task-manifest.schema.json"), encoding="utf-8") as f:
    TASK_MANIFEST_SCHEMA = json.load(f)

with open(os.path.join(CONTRACTS_DIR, "result-packet.schema.json"), encoding="utf-8") as f:
    RESULT_PACKET_SCHEMA = json.load(f)

STATES = ["CREATED", "QUEUED", "RUNNING", "WAITING_DEPENDENCY", "WAITING_APPROVAL",
         "WAITING_PROVIDER", "COMPLETED", "FAILED", "BLOCKED", "ESCALATION_REQUIRED",
         "WAITING_REVIEW_PROVIDER", "CANCELLED", "PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"]

# Transizioni di stato permesse - fail-closed: una transizione non elencata qui
# viene rifiutata con un'eccezione, non applicata silenziosamente.
ALLOWED_TRANSITIONS = {
    "CREATED": {"QUEUED", "BLOCKED", "WAITING_DEPENDENCY", "CANCELLED"},
    "QUEUED": {"RUNNING", "WAITING_DEPENDENCY", "WAITING_APPROVAL", "BLOCKED", "CANCELLED"},
    "WAITING_DEPENDENCY": {"QUEUED", "BLOCKED", "CANCELLED"},
    "RUNNING": {"COMPLETED", "FAILED", "WAITING_APPROVAL", "WAITING_PROVIDER",
               "ESCALATION_REQUIRED", "QUEUED", "RUNNING", "BLOCKED"},  # QUEUED = retry delimitato;
               # RUNNING->RUNNING = self-transition per bookkeeping (es. retry_count) senza
               # cambiare stato - un vero cambio di stato resta sempre esplicito altrove
    "WAITING_APPROVAL": {"COMPLETED", "FAILED", "QUEUED", "CANCELLED", "ESCALATION_REQUIRED",
                         "PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"},
                          # ESCALATION_REQUIRED = un umano ha rifiutato la patch proposta e la
                          # NEXUS Dynamic Specialist Review la instrada a un reviewer disponibile
                          # (mai direttamente FAILED - §NEXUS gap DYNAMIC_SPECIALIST_REVIEW)
                          # PROPOSAL_* = solo approval_effect ACCEPT_ONLY. Non sono COMPLETED
                          # e non tornano in coda.
    "WAITING_PROVIDER": {"RUNNING", "COMPLETED", "FAILED", "CANCELLED", "ESCALATION_REQUIRED",
                         "WAITING_APPROVAL", "BLOCKED", "QUEUED"},
                         # QUEUED = a specialist review returned REWORK_INSTRUCTIONS - the task
                         # goes back to the local worker for a fresh attempt, never resolved by
                         # the premium call itself (see ProviderConnectorV1._apply_rework).
    "ESCALATION_REQUIRED": {"WAITING_PROVIDER", "FAILED", "QUEUED", "WAITING_APPROVAL",
                          "COMPLETED", "CANCELLED", "WAITING_REVIEW_PROVIDER",
                          "ESCALATION_REQUIRED"},  # WAITING_APPROVAL/COMPLETED = la risoluzione
                          # dell'escalation (TIER3_CLAUDE/TIER4_CODEX) e' arrivata e verificata
                          # - se tocca/crea file reali che richiedono revisione va a
                          # WAITING_APPROVAL, altrimenti direttamente COMPLETED (scoperto in
                          # NEXUS TASK #0005, la prima escalation di questo Core risolta con
                          # un intero nuovo framework invece di un singolo campo dato).
                          # WAITING_REVIEW_PROVIDER = nessuno dei reviewer candidati (dinamici,
                          # non un singolo target fisso) e' AVAILABLE/LOW_QUOTA in questo momento.
                          # ESCALATION_REQUIRED->ESCALATION_REQUIRED = self-transition per
                          # bookkeeping (candidate tentato, stato osservato) senza cambiare stato,
                          # stesso pattern gia' usato da RUNNING->RUNNING.
    "WAITING_REVIEW_PROVIDER": {"ESCALATION_REQUIRED", "WAITING_REVIEW_PROVIDER", "CANCELLED",
                               "FAILED"},  # ESCALATION_REQUIRED = un reviewer candidato e'
                               # tornato disponibile, si riprende subito (nessun umano deve
                               # rifare nulla). Self-transition = poll che non trova ancora
                               # nessun candidato disponibile, solo bookkeeping (ultimo tentativo,
                               # stati osservati), mai una perdita di patch/verifier result.
    "BLOCKED": {"QUEUED", "CANCELLED", "WAITING_APPROVAL"},
    "COMPLETED": set(),
    "FAILED": {"QUEUED"},  # solo se un umano decide di ritentare esplicitamente
    "CANCELLED": set(),
    "PROPOSAL_ACCEPTED": set(),
    "PROPOSAL_REJECTED": set(),
}


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


COORDINATOR_ACQUIRE_TIMEOUT_S = 0.25   # tentativo breve e non bloccante: o si e' il coordinatore, o il recupero e' disabilitato
_COORDINATORS: dict = {}               # percorso della coda -> _Coordinator (uno per processo e per coda)
_COORDINATORS_GUARD = threading.Lock()


class _Coordinator:
    """COORDINATORE CANONICO del recupero dei task orfani (decisione D). Un solo processo alla volta, per coda, puo' recuperare: il ruolo e' un
    lock di processo (`IdentityLock`, lock del sistema operativo + identita' del possessore: nessun recupero per sola anzianita', vitalita'
    ignota = non acquisibile). Chi non lo tiene NON recupera: il recupero e' DISABILITATO (fail-closed), mai «provato lo stesso».
    LIMITE DICHIARATO: garantisce l'esclusivita' del RECUPERO, non la sicurezza di piu' scrittori concorrenti sul file JSON (il RLock locale
    protegge solo i thread di questo processo; le mutazioni pubbliche usano separatamente IdentityLock)."""

    def __init__(self, queue_path):
        self.path = str(queue_path) + ".coordinator"
        self.lock = None
        self.held = False
        self.reason = "COORDINATOR_NOT_ACQUIRED"

    def acquire(self):
        if self.held:
            return True
        from orchestrator_v1.core import identity_lock as _il
        lock = _il.IdentityLock(self.path, timeout=COORDINATOR_ACQUIRE_TIMEOUT_S, label="canonical-coordinator")
        try:
            lock.__enter__()
        except TimeoutError:                       # tenuto da un altro processo vivo o con vitalita' ignota (include l'acquisizione tardiva)
            self.reason = "COORDINATOR_HELD_BY_OTHER_OR_UNVERIFIABLE"
            return False
        except OSError as exc:                     # filesystem senza collegamenti fisici, percorso non scrivibile...
            self.reason = "COORDINATOR_LOCK_UNAVAILABLE_" + type(exc).__name__
            return False
        self.lock, self.held, self.reason = lock, True, None
        import atexit
        atexit.register(self.release)
        return True

    def release(self):
        lock, self.lock, self.held = self.lock, None, False
        if lock is None:
            return
        try:
            lock.__exit__(None, None, None)
        except Exception:                          # noqa: BLE001 - all'uscita il sistema operativo libera comunque il lock; il file puo' restare: DEAD = recuperabile
            pass


def coordinator_for(queue_path):
    key = os.path.abspath(str(queue_path))
    with _COORDINATORS_GUARD:
        return _COORDINATORS.setdefault(key, _Coordinator(key))


class TaskQueue:
    last_recovery = None                     # esito dell'ultimo tentativo di recupero (decisione D)
    DECISION_MODES = ("LEGACY_UNBOUND", "RECEIPT_BOUND")
    decision_mode = "LEGACY_UNBOUND"          # stamped on each NEW ACCEPT_ONLY proposal; RECEIPT_BOUND makes the bound receipt mandatory

    def __init__(self, path=None):
        self.path = os.path.normcase(os.path.realpath(path or os.path.join(RUNTIME_STATE_DIR, "task_queue_v1.json")))
        self._lock = threading.RLock()
        self._write_depth = 0
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if not os.path.exists(self.path):
            with self._write_transaction():
                if not os.path.exists(self.path):
                    self._save({})

    @contextmanager
    def _write_transaction(self):
        """One local-file transaction for cooperating writers; nested calls reuse it."""
        from orchestrator_v1.core.identity_lock import IdentityLock
        with self._lock:
            if self._write_depth:
                yield
                return
            with IdentityLock(self.path + ".writer", timeout=10.0, label="task-queue-writer"):
                self._write_depth = 1
                try:
                    yield
                finally:
                    self._write_depth = 0

    def _load(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def _save(self, data):
        temp_path = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, self.path)

    def submit(self, manifest, dependencies=None, action=None, action_params=None):
        """Registra un nuovo TASK_MANIFEST_V1 - valida contro lo schema PRIMA
        di accettarlo (fail-closed: un manifest non valido non entra mai in
        coda).

        `action`/`action_params` sono metadati SOLO di orchestrazione (quale
        funzione del deterministic/ollama worker eseguire e con quali
        parametri) - vivono nel record del TaskQueue, MAI dentro il manifest
        stesso, perche' TASK_MANIFEST_V1 e' additionalProperties:false per
        design (niente campi liberi nel contratto schema-validato - vedi
        §3-4 dell'architettura) - questa e' la separazione deliberata fra
        'intento del task' (manifest, contrattuale) e 'come orchestrarlo in
        pratica' (record, interno)."""
        errors = validate(manifest, TASK_MANIFEST_SCHEMA)
        if errors:
            raise AssertionError(f"TASK_MANIFEST_V1 non valido: {errors}")
        task_id = manifest["task_id"]
        with self._write_transaction():
            data = self._load()
            if task_id in data:
                raise AssertionError(f"task_id gia' esistente: {task_id}")
            record = {
                "task_id": task_id, "manifest": manifest, "state": "CREATED",
                "priority": manifest["priority"], "dependencies": dependencies or [],
                "action": action, "action_params": action_params or {},
                "executor": None, "retry_count": 0,
                "created_at": _now_iso(), "updated_at": _now_iso(),
                "started_at": None, "completed_at": None,
                "result_packet": None,
                "provenance": {"source": "orchestrator_v1_core", "created_by": manifest.get("created_by")},
                "escalation": None, "dispatch_claim": None,
                "dispatch_attempts": 0, "dispatch_next_attempt_at": None,
                "dispatch_last_error": None,
            }
            data[task_id] = record
            self._save(data)
            return record

    def submit_idempotent(self, manifest, *, idempotency_scope, idempotency_key,
                          dependencies=None, action=None, action_params=None):
        """Atomically return an existing scoped request or create one task.

        Scope includes trusted tenant and owner.  The caller-provided key is
        never global, so two authenticated users cannot discover or reuse one
        another's task.  A reused key with a different request fingerprint is
        rejected instead of silently returning the wrong operation.
        """
        errors = validate(manifest, TASK_MANIFEST_SCHEMA)
        if errors:
            raise AssertionError(f"TASK_MANIFEST_V1 non valido: {errors}")
        request_fingerprint = hashlib.sha256(json.dumps({
            "action": action,
            "action_params": action_params or {},
            "objective": manifest.get("objective"),
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        with self._write_transaction():
            data = self._load()
            for record in data.values():
                marker = record.get("idempotency") or {}
                if marker.get("scope") == idempotency_scope and marker.get("key") == idempotency_key:
                    if marker.get("request_fingerprint") != request_fingerprint:
                        raise AssertionError("idempotency key reused with a different request")
                    return record, False
            task_id = manifest["task_id"]
            if task_id in data:
                raise AssertionError(f"task_id gia' esistente: {task_id}")
            now = _now_iso()
            deps = dependencies or []
            initial_state = ("QUEUED" if all(data.get(dep, {}).get("state") == "COMPLETED"
                                             for dep in deps) else "WAITING_DEPENDENCY")
            record = {
                "task_id": task_id, "manifest": manifest, "state": initial_state,
                "priority": manifest["priority"], "dependencies": deps,
                "action": action, "action_params": action_params or {},
                "executor": None, "retry_count": 0, "created_at": now,
                "updated_at": now, "started_at": None, "completed_at": None,
                "result_packet": None,
                "provenance": {"source": "orchestrator_v1_core", "created_by": manifest.get("created_by")},
                "escalation": None, "dispatch_claim": None, "dispatch_attempts": 0,
                "dispatch_next_attempt_at": None, "dispatch_last_error": None,
                "idempotency": {"scope": idempotency_scope, "key": idempotency_key,
                                "request_fingerprint": request_fingerprint},
            }
            data[task_id] = record
            self._save(data)
            return record, True

    @staticmethod
    def _proposal_fingerprint(manifest, packet, params):
        return hashlib.sha256(json.dumps({
            "version": "ACCEPT_ONLY_V2",
            "manifest": manifest, "result_packet": packet,
            "action_params": params or {},
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode("utf-8")).hexdigest()

    @classmethod
    def _check_proposal_integrity(cls, record):
        marker = record.get("proposal_seal", record.get("idempotency")) or {}
        version = marker.get("fingerprint_version")
        if version is None:
            raise AssertionError("unsealed legacy proposal requires requalification")
        if version != "ACCEPT_ONLY_V2":
            raise AssertionError("unknown proposal fingerprint version")
        try:
            actual = cls._proposal_fingerprint(record["manifest"], record["result_packet"],
                                               record.get("action_params"))
        except (KeyError, TypeError, ValueError) as exc:
            raise AssertionError("invalid stored proposal content") from exc
        if actual != marker.get("request_fingerprint"):
            raise AssertionError("stored proposal fingerprint mismatch")

    def _stamp_mode(self):
        if self.decision_mode not in self.DECISION_MODES:
            raise AssertionError("unknown decision mode")
        return self.decision_mode

    @staticmethod
    def _check_decision(record, target, updates):
        """Every path into PROPOSAL_ACCEPTED/REJECTED passes here (transition is the only writer of that state).

        A receipt that is present is always validated and bound to this seal, and its reviewer may not be the creator.
        In RECEIPT_BOUND mode a receipt is mandatory and a SYNTHETIC one can never approve. LEGACY_UNBOUND without a
        receipt stays possible but is never presented as a bound decision."""
        from core.review_receipt import validate_receipt, proposal_fingerprint
        mode = record.get("decision_mode") or "LEGACY_UNBOUND"
        if mode not in TaskQueue.DECISION_MODES:
            raise AssertionError("unknown decision mode")
        receipt, decision = updates.get("review_receipt"), updates.get("proposal_decision")
        if receipt is None:
            if mode == "RECEIPT_BOUND":
                raise AssertionError("RECEIPT_BOUND proposal: a bound receipt is required")
            if isinstance(decision, dict) and decision.get("receipt_digest"):
                raise AssertionError("decision claims a receipt that is not attached")
            return
        try:
            validate_receipt(receipt)
        except ValueError as exc:
            raise AssertionError(f"invalid review receipt: {exc}") from exc
        action = "APPROVE" if target == "PROPOSAL_ACCEPTED" else "REJECT"
        if (receipt["verdict"] != action or not isinstance(decision, dict) or decision.get("action") != action
                or decision.get("receipt_digest") != receipt["receipt_digest"]):
            raise AssertionError("receipt does not justify this decision")
        if receipt["task_id"] != record["task_id"] or receipt["proposal_fingerprint"] != proposal_fingerprint(record):
            raise AssertionError("receipt not bound to this proposal")
        created_by = str((record.get("manifest") or {}).get("created_by") or "")
        if created_by and created_by.split(":")[-1] == receipt["reviewer"]["subject_id"]:
            raise AssertionError("self approval refused")
        if mode == "RECEIPT_BOUND" and action == "APPROVE" and receipt["review_kind"] != "PRINCIPAL":
            raise AssertionError("a synthetic review cannot approve a RECEIPT_BOUND proposal")

    @staticmethod
    def _protect_proposal_fields(record, updates, deciding=False):
        if record.get("approval_effect") == "ACCEPT_ONLY":
            protected = {"manifest", "result_packet", "action_params", "idempotency",
                         "approval_effect", "task_id", "state", "action", "dispatch_claim", "proposal_seal",
                         "decision_mode"}
            if not deciding:                       # decision and receipt are written only by the decision itself, once
                protected |= {"review_receipt", "proposal_decision"}
            if protected.intersection(updates):
                raise AssertionError("ACCEPT_ONLY proposal fields are immutable")

    def submit_accept_only_proposal(self, manifest, *, idempotency_scope, idempotency_key,
                                    result_packet, action_params=None,
                                    normalize_construction_times=False):
        """Atomically create an ACCEPT_ONLY proposal directly in WAITING_APPROVAL.

        For callers that only need a human decision recorded (approve/reject via
        the existing Jarvis path), never an execution: the record is never QUEUED,
        so no dispatcher can claim it between creation and the approval gate.
        Same scoped idempotency as submit_idempotent."""
        errors = validate(manifest, TASK_MANIFEST_SCHEMA)
        if errors:
            raise AssertionError(f"TASK_MANIFEST_V1 non valido: {errors}")
        errors = validate(result_packet, RESULT_PACKET_SCHEMA)
        if errors:
            raise AssertionError(f"RESULT_PACKET_V1 non valido: {errors}")
        if result_packet["task_id"] != manifest["task_id"]:
            raise AssertionError("RESULT_PACKET_V1 task_id mismatch")
        if result_packet["files_changed"]:
            raise AssertionError("ACCEPT_ONLY cannot attest file changes")
        request_fingerprint = self._proposal_fingerprint(manifest, result_packet, action_params)
        with self._write_transaction():
            data = self._load()
            for record in data.values():
                marker = record.get("idempotency") or {}
                if marker.get("scope") == idempotency_scope and marker.get("key") == idempotency_key:
                    if record.get("approval_effect") != "ACCEPT_ONLY":
                        raise AssertionError("idempotency key belongs to another operation")
                    stored = self._proposal_fingerprint(record["manifest"], record["result_packet"],
                                         record.get("action_params"))
                    if normalize_construction_times:
                        retry_manifest = dict(manifest, created_at=record["manifest"]["created_at"])
                        retry_packet = dict(result_packet,
                            start_time=record["result_packet"]["start_time"],
                            end_time=record["result_packet"]["end_time"])
                        request_fingerprint = self._proposal_fingerprint(
                            retry_manifest, retry_packet, action_params)
                    if stored != request_fingerprint:
                        raise AssertionError("idempotency key reused with a different request")
                    if marker.get("fingerprint_version") == "ACCEPT_ONLY_V2":
                        if marker.get("request_fingerprint") != stored:
                            raise AssertionError("stored proposal fingerprint mismatch")
                    elif marker.get("fingerprint_version") is not None:
                        raise AssertionError("unknown proposal fingerprint version")
                    else:
                        raise AssertionError("unsealed legacy proposal requires requalification")
                    return record, False
            task_id = manifest["task_id"]
            if task_id in data:
                raise AssertionError(f"task_id gia' esistente: {task_id}")
            now = _now_iso()
            record = {
                "task_id": task_id, "manifest": manifest, "state": "WAITING_APPROVAL",
                "priority": manifest["priority"], "dependencies": [],
                "action": None, "action_params": action_params or {},
                "executor": None, "retry_count": 0, "created_at": now,
                "updated_at": now, "started_at": None, "completed_at": None,
                "result_packet": result_packet, "approval_effect": "ACCEPT_ONLY", "decision_mode": self._stamp_mode(),
                "provenance": {"source": "orchestrator_v1_core", "created_by": manifest.get("created_by")},
                "escalation": None, "dispatch_claim": None, "dispatch_attempts": 0,
                "dispatch_next_attempt_at": None, "dispatch_last_error": None,
                "idempotency": {"scope": idempotency_scope, "key": idempotency_key,
                                "request_fingerprint": request_fingerprint, "fingerprint_version": "ACCEPT_ONLY_V2"},
            }
            data[task_id] = record
            self._save(data)
            return record, True

    def get(self, task_id):
        with self._lock:
            data = self._load()
            if task_id not in data:
                raise KeyError(f"task_id sconosciuto: {task_id}")
            return data[task_id]

    def list_all(self):
        with self._lock:
            return list(self._load().values())

    def list_by_state(self, state):
        return [t for t in self.list_all() if t["state"] == state]

    @staticmethod
    def _claim_is_valid(record, token):
        """COG-03 / C: the dispatch claim presented by an executor is still the record's claim and has not expired. Fail closed on anything unreadable."""
        claim = record.get("dispatch_claim")
        if not claim or claim.get("token") != token:
            return False
        try:
            return datetime.fromisoformat(claim["lease_expires_at"]) > datetime.now(timezone.utc)
        except (KeyError, TypeError, ValueError):
            return False

    def transition(self, task_id, new_state, *, _claim_token=None, _expected_claim_token=None,
                   _expected_state=None, _require_takeover_eligible=False, _expected_owner_id=None,
                   _expected_generation=None, _expected_executor_fence=None, **updates):
        """`_claim_token`: when given, the claim is verified INSIDE the same write transaction as the state change, so a claim that is lost,
        replaced or expired between a caller's earlier check and this write cannot be overtaken (no check-then-act window).
        `_expected_claim_token`: compare-and-swap of the current claim token inside the same write, including an expired lease
        that is being taken over. A reread before the write is not this check.
        `_expected_owner_id`, `_expected_generation` and `_expected_executor_fence` are the same in-write compare for recovery."""
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            if _claim_token is not None and not self._claim_is_valid(record, _claim_token):
                raise AssertionError(f"invalid or expired dispatch claim for {task_id}")
            if _expected_claim_token is not None:
                current_token = (record.get("dispatch_claim") or {}).get("token")
                if current_token != _expected_claim_token:
                    raise AssertionError(f"CLAIM_TAKEOVER_LOST for {task_id}")
            if _expected_owner_id is not None:
                current_owner = (record.get("dispatch_claim") or {}).get("owner_id")
                if current_owner != _expected_owner_id:
                    raise AssertionError(f"CLAIM_TAKEOVER_LOST for {task_id}")
            if _expected_generation is not None:
                try:
                    current_generation = int((record.get("dispatch_claim") or {}).get("generation") or 0)
                except (TypeError, ValueError):
                    raise AssertionError(f"CLAIM_TAKEOVER_LOST for {task_id}")
                if current_generation != int(_expected_generation):
                    raise AssertionError(f"CLAIM_TAKEOVER_LOST for {task_id}")
            if _expected_executor_fence is not None:
                claim = record.get("dispatch_claim") or {}
                current_fence = claim.get("executor_fence") or claim.get("token")
                if current_fence != _expected_executor_fence:
                    raise AssertionError(f"CLAIM_FENCE_MISMATCH for {task_id}")
            if _expected_state is not None and record.get("state") != _expected_state:
                raise AssertionError(f"CLAIM_STATE_MISMATCH for {task_id}")
            if _require_takeover_eligible:
                claim = record.get("dispatch_claim") or {}
                expired = True
                try:
                    expired = datetime.fromisoformat(claim["lease_expires_at"]) <= datetime.now(timezone.utc)
                except (KeyError, TypeError, ValueError):
                    expired = True
                holder_dead = False
                try:
                    from orchestrator_v1.core.identity_lock import process_state, DEAD
                    holder_pid = int(str(claim.get("owner_id", "")).rsplit(":", 1)[1])
                    holder_dead = process_state(holder_pid) == DEAD
                except (IndexError, ValueError, TypeError):
                    holder_dead = False
                if not expired and not holder_dead:
                    raise AssertionError(f"CLAIM_TAKEOVER_NOT_ELIGIBLE for {task_id}")
            deciding = new_state in {"PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"}
            self._protect_proposal_fields(record, updates, deciding=deciding)
            current = record["state"]
            if deciding:
                self._check_proposal_integrity(record)
                self._check_decision(record, new_state, updates)
            if new_state not in ALLOWED_TRANSITIONS.get(current, set()):
                raise AssertionError(f"Transizione non permessa: {current} -> {new_state} "
                                    f"(task {task_id})")
            if record.get("approval_effect") == "ACCEPT_ONLY" and current == "WAITING_APPROVAL":
                if new_state not in {"PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED", "CANCELLED"}:
                    raise AssertionError(
                        f"ACCEPT_ONLY non puo' uscire da WAITING_APPROVAL verso {new_state}")
            if new_state in {"PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"} and record.get("approval_effect") != "ACCEPT_ONLY":
                raise AssertionError("gli stati proposta richiedono approval_effect=ACCEPT_ONLY")
            if current == "BLOCKED" and new_state == "WAITING_APPROVAL":
                if record.get("approval_effect") != "ACCEPT_ONLY" or not record.get("result_packet"):
                    raise AssertionError(
                        "BLOCKED -> WAITING_APPROVAL solo per una proposta ACCEPT_ONLY gia' persistita")
            if "proposal_seal" in updates:
                raise AssertionError("proposal seal is queue-owned")
            if updates.get("approval_effect") == "ACCEPT_ONLY":
                if current != "RUNNING" or new_state != "WAITING_APPROVAL":
                    raise AssertionError("invalid ACCEPT_ONLY creation transition")
                if set(updates) != {"approval_effect", "result_packet"}:
                    raise AssertionError("unexpected ACCEPT_ONLY creation fields")
                packet = updates["result_packet"]
                errors = validate(packet, RESULT_PACKET_SCHEMA)
                if errors or packet["task_id"] != task_id or packet["files_changed"]:
                    raise AssertionError("invalid ACCEPT_ONLY result packet")
                record["proposal_seal"] = {
                    "fingerprint_version": "ACCEPT_ONLY_V2",
                    "request_fingerprint": self._proposal_fingerprint(
                        record["manifest"], packet, record.get("action_params")),
                }
                record["decision_mode"] = self._stamp_mode()
            record["state"] = new_state
            record["updated_at"] = _now_iso()
            if new_state == "RUNNING" and record["started_at"] is None:
                record["started_at"] = _now_iso()
            if new_state in ("COMPLETED", "FAILED", "CANCELLED"):
                record["completed_at"] = _now_iso()
            for k, v in updates.items():
                record[k] = v
            data[task_id] = record
            self._save(data)
            return record

    def finalize_research_extraction(self, task_id, *, expected_record, packet, extraction, receipt=None):
        """Seal exact quotes in the same transaction as the approval transition. TC-07: when the result came through the local bridge the exact
        receipt (task, claim, attempt, bridge, identity scheme, digests, result id) is persisted by THIS write, never by a later one."""
        from core.research_extraction_handler import ResearchExtractionHandler
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            if record != expected_record:
                raise AssertionError("extraction record changed before finalization")
            if record["state"] not in {"RUNNING", "WAITING_PROVIDER"} or record.get("action") != "research_extraction":
                raise AssertionError("invalid extraction state or action")
            manifest = record["manifest"]
            if manifest.get("premium_allowed") is not False or manifest.get("repo_scope") != "read-only":
                raise AssertionError("invalid extraction scope")
            params = record.get("action_params") or {}
            if set(params) != {"source_lines"}:
                raise AssertionError("unexpected extraction inputs")
            verified = ResearchExtractionHandler().verify(record, json.dumps(extraction, allow_nan=False))
            if not verified.passed:
                raise AssertionError("extraction not source bound")
            if validate(packet, RESULT_PACKET_SCHEMA) or packet["task_id"] != task_id or packet["files_changed"] or packet["decision"] != "PROPOSAL_AWAITING_APPROVAL":
                raise AssertionError("invalid extraction packet")
            lines = params["source_lines"]
            digest = hashlib.sha256(json.dumps(lines, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
            params = dict(params, source_sha256=digest, extraction=verified.parsed_output,
                          evidence_scope="EXACT_QUOTE_ONLY", execution_authorized=False)
            record.update(state="WAITING_APPROVAL", updated_at=_now_iso(),
                          approval_effect="ACCEPT_ONLY", result_packet=packet, action_params=params,
                          decision_mode=self._stamp_mode(),
                          proposal_seal={"fingerprint_version": "ACCEPT_ONLY_V2",
                            "request_fingerprint": self._proposal_fingerprint(manifest, packet, params)})
            if receipt:
                record["bridge_receipt"] = dict(receipt, applied_state="WAITING_APPROVAL")
            self._save(data)
            return record

    def annotate(self, task_id, **updates):
        """Atomically attach diagnostics without pretending a state transition."""
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            self._protect_proposal_fields(record, updates)
            if updates.get("approval_effect") == "ACCEPT_ONLY" or "proposal_seal" in updates:
                raise AssertionError("ACCEPT_ONLY creation requires a queue transition")
            record["updated_at"] = _now_iso()
            for key, value in updates.items():
                record[key] = value
            data[task_id] = record
            self._save(data)
            return record

    def decide_accept_only(self, task_id, action):
        """Atomically accept or reject an ACCEPT_ONLY proposal.

        Returns (record, changed). A repeated decision on the matching
        terminal state is a no-op. It never queues the task and never
        overwrites the stored result packet.
        """
        if action not in {"APPROVE", "REJECT"}:
            raise AssertionError(f"decisione proposta sconosciuta: {action}")
        target = "PROPOSAL_ACCEPTED" if action == "APPROVE" else "PROPOSAL_REJECTED"
        with self._write_transaction():
            current = self.get(task_id)
            if current.get("approval_effect") != "ACCEPT_ONLY":
                raise AssertionError("decide_accept_only richiede approval_effect=ACCEPT_ONLY")
            self._check_proposal_integrity(current)
            if (current.get("decision_mode") or "LEGACY_UNBOUND") == "RECEIPT_BOUND":
                raise AssertionError("RECEIPT_BOUND proposal: use decide_accept_only_bound")
            if current["state"] == target:
                return current, False
            if current["state"] != "WAITING_APPROVAL":
                raise AssertionError(
                    f"Transizione non permessa: {current['state']} -> {target} (task {task_id})")
            updated = self.transition(
                task_id, target,
                proposal_decision={"action": action, "decided_at": _now_iso(), "decision_basis": "LEGACY_UNBOUND"})
            return updated, True

    def decide_accept_only_bound(self, task_id, action, receipt):
        """Atomically accept or reject an ACCEPT_ONLY proposal AND persist the review receipt that justifies it.

        Same state machine as decide_accept_only, but the decision cannot exist without its receipt: both are written in one
        queue transaction. A repeat with the same receipt is a no-op; a different receipt, or a decision recorded without
        one, is refused (a recorded decision is never rewritten). The receipt must be bound to this proposal's seal.
        Returns (record, changed). Execution is never authorized."""
        from core.review_receipt import validate_receipt, proposal_fingerprint
        if action not in {"APPROVE", "REJECT"}:
            raise AssertionError(f"decisione proposta sconosciuta: {action}")
        try:
            validate_receipt(receipt)
        except ValueError as exc:
            raise AssertionError(f"invalid review receipt: {exc}") from exc
        if receipt["verdict"] != action:
            raise AssertionError("receipt verdict does not match the decision")
        target = "PROPOSAL_ACCEPTED" if action == "APPROVE" else "PROPOSAL_REJECTED"
        with self._write_transaction():
            current = self.get(task_id)
            if current.get("approval_effect") != "ACCEPT_ONLY":
                raise AssertionError("decide_accept_only_bound richiede approval_effect=ACCEPT_ONLY")
            self._check_proposal_integrity(current)
            if receipt["task_id"] != task_id or receipt["proposal_fingerprint"] != proposal_fingerprint(current):
                raise AssertionError("receipt not bound to this proposal")
            if current["state"] == target:
                stored = current.get("review_receipt")
                if isinstance(stored, dict) and stored.get("receipt_digest") == receipt["receipt_digest"]:
                    return current, False
                raise AssertionError("decision already recorded with a different receipt")
            if current["state"] != "WAITING_APPROVAL":
                raise AssertionError(f"Transizione non permessa: {current['state']} -> {target} (task {task_id})")
            updated = self.transition(
                task_id, target, review_receipt=json.loads(json.dumps(receipt)),
                proposal_decision={"action": action, "decided_at": _now_iso(),
                                   "receipt_digest": receipt["receipt_digest"], "review_kind": receipt["review_kind"],
                                   "independence": receipt["independence"]})
            return updated, True

    def record_delivery_once(self, task_id, delivery_key, *, metadata=None):
        """Persist an outbound-delivery key exactly once.

        The check and write deliberately share the queue lock so polling loops,
        concurrent callbacks, and process restarts cannot turn one durable state
        transition into repeated user notifications.  This records delivery
        intent, not a secret or provider payload.
        """
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            deliveries = dict(record.get("notification_deliveries") or {})
            if delivery_key in deliveries:
                return False
            deliveries[delivery_key] = {
                "recorded_at": _now_iso(),
                "metadata": dict(metadata or {}),
            }
            record["notification_deliveries"] = deliveries
            record["updated_at"] = _now_iso()
            data[task_id] = record
            self._save(data)
            return True

    def try_promote(self, task_id):
        """Se un task e' WAITING_DEPENDENCY e tutte le sue dependencies sono
        ora COMPLETED, lo promuove a QUEUED. Necessario perche' un task puo'
        essere sottomesso PRIMA che la sua dipendenza sia stata processata
        (submit() controlla le dependencies una sola volta, al momento
        della sottomissione - senza questa promozione esplicita il task
        resterebbe bloccato per sempre)."""
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            if record["state"] != "WAITING_DEPENDENCY":
                return record
            deps_ok = all(data.get(d, {}).get("state") == "COMPLETED" for d in record["dependencies"])
            if deps_ok:
                return self.transition(task_id, "QUEUED")
            return record

    def next_runnable(self):
        """Ritorna il prossimo task QUEUED con priorita' piu' alta e tutte le
        dependencies COMPLETED - None se nessuno e' eseguibile ora."""
        with self._lock:
            data = self._load()
            queued = [t for t in data.values() if t["state"] == "QUEUED"]
            priority_rank = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
            runnable = []
            for t in queued:
                deps_ok = all(data.get(d, {}).get("state") == "COMPLETED"
                              for d in t["dependencies"])
                if deps_ok:
                    runnable.append(t)
            if not runnable:
                return None
            runnable.sort(key=lambda t: (priority_rank.get(t["priority"], 9), t["created_at"]))
            return runnable[0]

    def claim_next(self, owner_id, lease_seconds=900):
        """Atomically claim one runnable task without bypassing the Router."""
        with self._write_transaction():
            data = self._load()
            now = datetime.now(timezone.utc)
            priority_rank = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
            candidates = []
            changed = False
            for record in data.values():
                if record["state"] == "WAITING_DEPENDENCY" and all(
                        data.get(dep, {}).get("state") == "COMPLETED"
                        for dep in record.get("dependencies", [])):
                    record["state"] = "QUEUED"
                    record["updated_at"] = _now_iso()
                    changed = True
                if record["state"] != "QUEUED":
                    continue
                if record.get("approval_effect") == "ACCEPT_ONLY":
                    continue
                next_at = record.get("dispatch_next_attempt_at")
                if next_at and datetime.fromisoformat(next_at) > now:
                    continue
                claim = record.get("dispatch_claim")
                if claim:
                    expires = datetime.fromisoformat(claim["lease_expires_at"])
                    if expires > now:
                        continue
                    record["dispatch_claim"] = None
                    changed = True
                if all(data.get(dep, {}).get("state") == "COMPLETED"
                       for dep in record.get("dependencies", [])):
                    candidates.append(record)
            if not candidates:
                if changed:
                    self._save(data)
                return None
            candidates.sort(key=lambda item: (
                priority_rank.get(item.get("priority"), 9), item.get("created_at", "")))
            record = candidates[0]
            token = uuid.uuid4().hex
            record["dispatch_claim"] = {
                "owner_id": owner_id, "token": token, "executor_fence": token, "generation": 1,
                "claimed_at": now.isoformat(),
                "lease_expires_at": (now + timedelta(seconds=lease_seconds)).isoformat(),
            }
            record["dispatch_attempts"] = int(record.get("dispatch_attempts") or 0) + 1
            record["updated_at"] = _now_iso()
            data[record["task_id"]] = record
            self._save(data)
            return record

    def assert_claim(self, task_id, token):
        with self._lock:
            record = self.get(task_id)
            claim = record.get("dispatch_claim")
            if claim and claim.get("token") != token:
                raise AssertionError(f"task {task_id} claimed by another dispatcher")
            if token and (not claim or claim.get("token") != token):
                raise AssertionError(f"invalid or expired dispatch claim for {task_id}")
            if token and claim:                      # F-RL-28: la scadenza e' validata anche qui (non solo alla riassegnazione)
                try:
                    expired = datetime.fromisoformat(claim["lease_expires_at"]) <= datetime.now(timezone.utc)
                except (KeyError, TypeError, ValueError):
                    expired = True                   # scadenza assente o illeggibile: fail-closed
                if expired:
                    raise AssertionError(f"invalid or expired dispatch claim for {task_id}")
            return record

    def release_claim(self, task_id, token, *, retry_after_seconds=None, error=None):
        with self._write_transaction():
            data = self._load()
            record = data[task_id]
            claim = record.get("dispatch_claim")
            if not claim or claim.get("token") != token:
                return False
            record["dispatch_claim"] = None
            # A successful claim release must not erase a fail-closed diagnostic
            # persisted by the dispatcher after the task already became BLOCKED.
            if error is not None:
                record["dispatch_last_error"] = str(error)[:500]
            record["dispatch_next_attempt_at"] = (
                (datetime.now(timezone.utc) + timedelta(seconds=retry_after_seconds)).isoformat()
                if retry_after_seconds else None)
            record["updated_at"] = _now_iso()
            self._save(data)
            return True

    def recover_orphaned_running(self, owner_id):
        """Classify ambiguous in-flight work fail-closed after a restart.

        Decisione D: SOLO il coordinatore canonico recupera. Chi non lo ottiene (tenuto da un altro processo vivo, vitalita' ignota,
        lock non disponibile) NON recupera: restituisce [] e `last_recovery` dice perche' (recupero DISABILITATO, non tentato lo stesso)."""
        coordinator = coordinator_for(self.path)
        if not coordinator.acquire():
            self.last_recovery = {"enabled": False, "reason": coordinator.reason, "recovered": 0}
            return []
        self.last_recovery = {"enabled": True, "reason": None}
        with self._write_transaction():
            data = self._load()
            recovered = []
            for record in data.values():
                if record["state"] != "RUNNING":
                    continue
                record["state"] = "BLOCKED"
                record["dispatch_claim"] = None
                record["dispatch_last_error"] = "ORPHANED_RUNNING_AFTER_RESTART"
                record["recovery"] = {"classification": "ORPHANED_RUNNING_AFTER_RESTART",
                                      "recovered_by": owner_id, "recovered_at": _now_iso()}
                record["updated_at"] = _now_iso()
                recovered.append(record["task_id"])
            if recovered:
                self._save(data)
            self.last_recovery["recovered"] = len(recovered)
            return recovered


def new_task_id(prefix="TASK"):
    return f"{prefix}_{uuid.uuid4().hex[:12].upper()}"

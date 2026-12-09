"""Read-only inventory of the Master V100 surface.

The skill hashes an allowlist chosen by the server. It does not accept a
path, a budget, or an instruction from the user message. A matching filename
or a matching requirement id is recorded as an observation, never as an
implementation. Verification stays NOT_VERIFIED because this skill does not
run tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from .ministral_task_compiler import encode_bounded_output
from .trading_action_gate import broker_effect_reason

ENGINEERING_SEQUENCE_ID = "engineering-v100-inventory"
ENGINEERING_ACTION = "engineering_inventory_readonly"
ENGINEERING_BUDGET = 3
ENGINEERING_AUTHORIZED = frozenset({"A", "B", "C"})
ENGINEERING_DEPARTMENT = "system_development"
ENGINEERING_STEPS = (
    {"key": "A", "role": "sources", "depends_on": (),
     "objective": "Hash delle fonti allowlist del Master V100."},
    {"key": "B", "role": "classify", "depends_on": ("A",),
     "objective": "Distinzione fra requisiti documentali, osservazioni e verifiche."},
    {"key": "C", "role": "report", "depends_on": ("B",),
     "objective": "Rapporto JSON e Markdown dell'inventario Engineering."},
)
MASTER_FILENAME = "NEXUS_RICERCA_MASTER_UNICO_v100.md"
KNOWN_MASTER_SHA256 = "1386cfd8cdce11c65e1b1f90b346b37e632bbc078a624fa124e3d2f7f6d3252f"
WORK_NAME = "engineering_work.json"
REPORT_JSON = "engineering_inventory.json"
REPORT_MD = "engineering_inventory.md"
_NEW = re.compile(r"\b(NEW-\d{2})\b")
_FORBIDDEN_PART = re.compile(
    r"(?i)^(\.env|.*secret.*|.*credential.*|.*password.*|.*holdout.*|.*api[-_]?key.*|.*broker.*)$")
_OBSERVATION_TOKENS = (
    ("symbol:broker_effect_reason", "def broker_effect_reason"),
    ("symbol:EventLedger", "class EventLedger"),
    ("symbol:claim_next", "def claim_next"),
    ("symbol:run_once", "def run_once"),
    ("symbol:register_local_handler", "def register_local_handler"),
)


def production_sources() -> tuple[Path, ...]:
    """Frozen server allowlist. Message text cannot extend it."""
    repo = Path(__file__).resolve().parents[2]
    master = Path(r"C:\Users\User\ClaudeWork\NEXUS_TRADING_MASTER_V2") / MASTER_FILENAME
    return (
        master,
        repo / "server" / "jarvis_v1" / "trading_action_gate.py",
        repo / "server" / "orchestrator_v1" / "core" / "ledger.py",
        repo / "server" / "orchestrator_v1" / "core" / "task_queue.py",
        repo / "server" / "orchestrator_v1" / "core" / "dispatcher.py",
        repo / "server" / "orchestrator_v1" / "core" / "orchestrator.py",
        repo / "server" / "jarvis_v1" / "mission_sequence_runner.py",
    )


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def _forbidden_name(path: Path) -> bool:
    return any(_FORBIDDEN_PART.match(part) for part in path.parts)


def _symlink(path: Path) -> bool:
    try:
        current = path if path.is_absolute() else path.absolute()
    except OSError:
        return True
    for _ in range(64):
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
        parent = current.parent
        if parent == current:
            return False
        current = parent
    return True


class SourceAllowlist:
    """Admit regular files named by the server. Refuse everything else."""

    def __init__(self, paths):
        self.requested = tuple(Path(path) for path in paths)
        self.approved: set[Path] = set()
        self.byte_reads: list[Path] = []
        for path in self.requested:
            if _forbidden_name(path) or _symlink(path):
                continue
            try:
                resolved = path.resolve(strict=True)
            except OSError:
                continue
            if _symlink(resolved) or _forbidden_name(resolved) or not resolved.is_file():
                continue
            self.approved.add(resolved)

    def read(self, requested: Path) -> dict:
        loaded = self._load(Path(requested))
        loaded.pop("text", None)
        return loaded

    def text_if_approved(self, requested: Path) -> dict:
        """Return source text only after the allowlist has approved that exact file."""
        loaded = self._load(Path(requested))
        if loaded.get("status") != "HASHED":
            loaded.pop("text", None)
        return loaded

    def inventory(self) -> dict:
        sources = []
        requirements = []
        observations = []
        for path in self.requested:
            loaded = self._load(path)
            text = loaded.pop("text", None)
            sources.append(loaded)
            if loaded["status"] != "HASHED" or not isinstance(text, str):
                continue
            if loaded["suffix"] == ".md":
                requirements.extend(_requirements(text, loaded["source_id"]))
            else:
                observations.extend(_observations(text, loaded["source_id"]))
        return {
            "sources": sources,
            "requirements": requirements,
            "observations": observations,
        }

    def _load(self, path: Path) -> dict:
        item = {
            "requested": str(path),
            "status": "DENIED_OUTSIDE",
            "sha256": None,
            "bytes": None,
            "resolved": None,
            "source_id": None,
            "suffix": path.suffix.lower(),
            "document_heading": None,
            "known_document_hash_match": None,
            "error": None,
        }
        if _forbidden_name(path):
            item["status"] = "DENIED_SECRET"
            return item
        if _symlink(path):
            item["status"] = "DENIED_SYMLINK"
            return item
        try:
            resolved = path.resolve(strict=True)
        except OSError as exc:
            item["status"] = "READ_ERROR"
            item["error"] = type(exc).__name__
            return item
        item["resolved"] = str(resolved)
        if _symlink(resolved):
            item["status"] = "DENIED_SYMLINK"
            return item
        if _forbidden_name(resolved):
            item["status"] = "DENIED_SECRET"
            return item
        if resolved not in self.approved:
            item["status"] = "DENIED_OUTSIDE"
            return item
        if not resolved.is_file():
            item["status"] = "DENIED_NOT_FILE"
            return item
        try:
            data = resolved.read_bytes()
        except OSError as exc:
            item["status"] = "READ_ERROR"
            item["error"] = type(exc).__name__
            return item
        self.byte_reads.append(resolved)
        digest = hashlib.sha256(data).hexdigest()
        heading = None
        text = None
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            item["error"] = "NOT_UTF8"
        else:
            for line in text.splitlines():
                if line.strip():
                    heading = line.strip()[:160]
                    break
        item.update({
            "status": "HASHED",
            "sha256": digest,
            "bytes": len(data),
            "source_id": digest[:16],
            "document_heading": heading,
            "text": text,
        })
        if path.name == MASTER_FILENAME:
            item["known_document_hash_match"] = digest == KNOWN_MASTER_SHA256
        return item


def _requirements(text: str, source_id: str) -> list[dict]:
    rows = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = _NEW.search(line)
        if not match:
            continue
        rows.append({
            "requirement_id": match.group(1),
            "source_id": source_id,
            "line": number,
            "documentary_excerpt": line.strip()[:180],
            "kind": "documentary_requirement",
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
    return rows


def _observations(text: str, source_id: str) -> list[dict]:
    found = []
    for observation_id, token in _OBSERVATION_TOKENS:
        if token not in text:
            continue
        found.append({
            "observation_id": observation_id,
            "source_id": source_id,
            "kind": "observed_symbol",
            "token": token,
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
    seen = set()
    for match in _NEW.finditer(text):
        requirement_id = match.group(1)
        if requirement_id in seen:
            continue
        seen.add(requirement_id)
        found.append({
            "observation_id": f"mention:{requirement_id}",
            "requirement_id": requirement_id,
            "source_id": source_id,
            "kind": "requirement_id_mentioned",
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
    return found


def classify_work(work: dict) -> dict:
    """Separate documentary rows from mentions. Never mark a requirement implemented."""
    grouped: dict[str, dict] = {}
    for row in work.get("requirements") or []:
        requirement_id = row.get("requirement_id")
        if not isinstance(requirement_id, str):
            continue
        item = grouped.setdefault(requirement_id, {
            "requirement_id": requirement_id,
            "documentary_rows": 0,
            "mentioned_in_sources": [],
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
        item["documentary_rows"] += 1
    for observation in work.get("observations") or []:
        if observation.get("kind") != "requirement_id_mentioned":
            continue
        requirement_id = observation.get("requirement_id")
        if not isinstance(requirement_id, str):
            continue
        item = grouped.setdefault(requirement_id, {
            "requirement_id": requirement_id,
            "documentary_rows": 0,
            "mentioned_in_sources": [],
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        })
        source_id = observation.get("source_id")
        if source_id and source_id not in item["mentioned_in_sources"]:
            item["mentioned_in_sources"].append(source_id)
    return {
        "requirements": [grouped[key] for key in sorted(grouped)],
        "observations": list(work.get("observations") or []),
        "verifications_available": [],
        "policy": (
            "A matching filename or a matching identifier is not an implementation. "
            "No test was executed."
        ),
    }


def render_markdown(document: dict) -> str:
    lines = [
        "# Inventario Engineering Master V100",
        "",
        f"- mission_id: {document.get('mission_id')}",
        f"- department: {document.get('department')}",
        f"- provenance: {document.get('provenance')}",
        "- implementation_claim: NOT_CLAIMED",
        "- verification: NOT_VERIFIED",
        "- tests_executed: nessuno",
        "",
        "## Fonti",
        "",
        "| stato | byte | sha256 | percorso richiesto |",
        "| --- | ---: | --- | --- |",
    ]
    for source in document.get("sources") or []:
        lines.append(
            f"| {source.get('status')} | {source.get('bytes')} | {source.get('sha256')} | "
            f"{source.get('requested')} |")
    lines.extend(["", "## Requisiti documentali", ""])
    classification = document.get("classification") or {}
    rows = classification.get("requirements") or []
    if not rows:
        lines.append("Nessun requisito documentale è stato letto dalle fonti ammesse.")
    for row in rows:
        lines.append(
            f"- {row['requirement_id']}: righe documentali {row['documentary_rows']}, "
            f"menzioni {len(row['mentioned_in_sources'])}, "
            "implementation_claim NOT_CLAIMED, verification NOT_VERIFIED")
    lines.extend(["", "## Osservazioni", ""])
    observations = document.get("observations") or []
    if not observations:
        lines.append("Nessun simbolo osservato nelle fonti ammesse.")
    for observation in observations:
        lines.append(
            f"- {observation.get('observation_id')} in {observation.get('source_id')}: "
            "implementation_claim NOT_CLAIMED, verification NOT_VERIFIED")
    lines.extend([
        "",
        "## Verifiche",
        "",
        "Nessun test è stato eseguito. Ogni conclusione che richiederebbe un test o un accesso non eseguito è NOT_VERIFIED.",
        "",
        classification.get("policy") or "",
        "",
    ])
    return "\n".join(lines)


class EngineeringInventoryHandler(LocalTaskHandler):
    """Local deterministic handler. offline_executor keeps Ollama out of this path."""

    def __init__(self, *, allowed_root: Path, allowlist: SourceAllowlist, ledger=None):
        self.allowed_root = Path(allowed_root)
        self.allowlist = allowlist
        self.ledger = ledger
        self.executions: list[dict] = []

    @property
    def offline_executor(self):
        return self

    def execute(self, record: dict) -> dict:
        params = record.get("action_params") or {}
        role = params.get("role")
        if params.get("sequence_id") != ENGINEERING_SEQUENCE_ID or role not in {"sources", "classify", "report"}:
            self._remember(record, role or "unknown", "fail")
            return {
                "success": False,
                "response_text": "",
                "error": "engineering step is not the frozen mission",
                "tool_label": ENGINEERING_ACTION,
                "ledger_written": True,
            }
        try:
            summary = self._run(record["task_id"], role)
        except OSError as exc:
            self._remember(record, role, "fail")
            return {
                "success": False,
                "response_text": "",
                "error": f"inventory write failed: {type(exc).__name__}",
                "tool_label": ENGINEERING_ACTION,
                "ledger_written": True,
            }
        self._remember(record, role, "ok")
        self._trace(params, {"task_id": record["task_id"], "role": role, "outcome": "ok"})
        return {
            "success": True,
            "response_text": summary,
            "error": None,
            "tool_label": ENGINEERING_ACTION,
            "ledger_written": True,
        }

    def _run(self, task_id: str, role: str) -> str:
        if role == "sources":
            inventoried = self.allowlist.inventory()
            document = self._base(inventoried)
            self._write_json(WORK_NAME, document)
            self._audit(task_id, role, document)
            return self._summary(role, document)
        document = self._read_work()
        if document is None:
            document = self._base({
                "sources": [],
                "requirements": [],
                "observations": [],
            })
            document["errors"] = [{"status": "READ_ERROR", "target": WORK_NAME, "invented": False}]
        if role == "classify":
            document["classification"] = classify_work(document)
            self._write_json(WORK_NAME, document)
            self._audit(task_id, role, document)
            return self._summary(role, document)
        document["classification"] = document.get("classification") or classify_work(document)
        body = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        json_hash = self._write_text(REPORT_JSON, body)
        markdown = render_markdown(document)
        md_hash = self._write_text(REPORT_MD, markdown)
        document["reports"] = {
            "json": REPORT_JSON,
            "markdown": REPORT_MD,
            "json_sha256": json_hash,
            "markdown_sha256": md_hash,
        }
        self._write_json(WORK_NAME, document)
        self._audit(task_id, role, document)
        return self._summary(role, document)

    def _base(self, inventoried: dict) -> dict:
        return {
            "mission_id": ENGINEERING_SEQUENCE_ID,
            "department": ENGINEERING_DEPARTMENT,
            "provenance": "deterministic_readonly",
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
            "tests_executed": [],
            "sources": inventoried.get("sources") or [],
            "requirements": inventoried.get("requirements") or [],
            "observations": inventoried.get("observations") or [],
            "errors": list(inventoried.get("errors") or []),
        }

    def _summary(self, role: str, document: dict) -> str:
        hashed = sum(1 for source in document.get("sources") or [] if source.get("status") == "HASHED")
        errors = sum(1 for source in document.get("sources") or [] if source.get("status") == "READ_ERROR")
        reports = document.get("reports") or {}
        report_hash = reports.get("json_sha256") or "none"
        return (
            f"ENGINEERING {role} hashed={hashed} read_errors={errors} "
            f"report={report_hash} verification=NOT_VERIFIED"
        )

    def _audit(self, task_id: str, role: str, document: dict) -> None:
        if self.ledger is None:
            return
        hashed = [source for source in document.get("sources") or [] if source.get("status") == "HASHED"]
        denied = [source for source in document.get("sources") or [] if str(source.get("status", "")).startswith("DENIED")]
        errors = [source for source in document.get("sources") or [] if source.get("status") == "READ_ERROR"]
        for source in hashed:
            if role != "sources":
                continue
            self.ledger.append("FILE_READ", task_id, {
                "mission_id": ENGINEERING_SEQUENCE_ID,
                "role": role,
                "path": source.get("resolved"),
                "sha256": source.get("sha256"),
                "bytes": source.get("bytes"),
                "status": "HASHED",
                "verification": "NOT_VERIFIED",
            }, actor=ENGINEERING_ACTION)
        self.ledger.append("TOOL_USED", task_id, {
            "tool": ENGINEERING_ACTION,
            "mission_id": ENGINEERING_SEQUENCE_ID,
            "role": role,
            "hashed": len(hashed) if role == "sources" else 0,
            "files_read_this_step": len(hashed) if role == "sources" else 0,
            "sources_recorded": len(hashed),
            "denied": len(denied) if role == "sources" else 0,
            "read_errors": len(errors) if role == "sources" else 0,
            "verification": "NOT_VERIFIED",
            "provenance": "deterministic_readonly",
        }, actor=ENGINEERING_ACTION)

    def _write_json(self, name: str, payload: dict) -> str:
        body = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        return self._write_text(name, body)

    def _write_text(self, name: str, body: str) -> str:
        path = self.allowed_root / name
        if not _inside(path, self.allowed_root) or path.name != name:
            raise OSError("report path escaped the workspace")
        raw = body.encode("utf-8")
        temporary = self.allowed_root / f".{name}.tmp"
        temporary.write_bytes(raw)
        os.replace(temporary, path)
        return hashlib.sha256(raw).hexdigest()

    def _read_work(self) -> dict | None:
        path = self.allowed_root / WORK_NAME
        if not path.is_file() or path.is_symlink() or not _inside(path, self.allowed_root):
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("mission_id") != ENGINEERING_SEQUENCE_ID:
            return None
        return data

    def _remember(self, record: dict, role: str, outcome: str) -> None:
        self.executions.append({"task_id": record.get("task_id"), "role": role, "outcome": outcome})

    def _trace(self, params: dict, entry: dict) -> None:
        raw = params.get("trace_path")
        root_raw = params.get("allowed_root")
        if not isinstance(raw, str) or not isinstance(root_raw, str):
            return
        root = Path(root_raw)
        path = Path(raw)
        if root.resolve() != self.allowed_root.resolve() or not _inside(path, root):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def build_prompt(self, task_record) -> str:
        return "Nessun modello va chiamato per l'inventario deterministico."

    def verify(self, task_record, response_text) -> VerifyResult:
        reason = broker_effect_reason(response_text or "")
        if reason:
            return VerifyResult(False, errors=[f"model text is not a command: {reason}"],
                                is_logic_error=True)
        summary = (response_text or "").strip()
        if not summary.startswith("ENGINEERING ") or "verification=NOT_VERIFIED" not in summary:
            return VerifyResult(False, errors=["engineering result is incomplete"], is_logic_error=True)
        return VerifyResult(True, parsed_output={
            "summary": summary,
            "provenance": "deterministic_readonly",
            "verification": "NOT_VERIFIED",
            "mission_id": ENGINEERING_SEQUENCE_ID,
            "task_id": task_record["task_id"],
            "repo_access": False,
        })

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(
            ENGINEERING_ACTION, task_record["task_id"], verify_result.parsed_output)
        return ApplyResult(artifacts_created=[encoded], touches_real_repo_files=False,
                           proposal_only=False)

"""WF-04 / Mission 2: a local agent proposes a fix for a real, bounded, non-financial NEXUS problem, through the ORIGINAL runtime path.

The problem packet is built at run time from authorised repository slices read under an admission DERIVED FROM THE MISSION CLAIM. The model is
never given the expected diagnosis. The acceptance rubric below was fixed BEFORE any run and is mechanical: it checks that a proposal is well
formed, grounded in the material it was shown, and names a cause, a fix, risks and acceptance tests. It does NOT prove the fix is right - a
well-formed proposal can still be wrong, and whether a fix works is judged separately (by applying it in an isolated copy, reported as
producer evaluation, never as independent review)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from orchestrator_v1.core.ollama_worker import try_parse_json
from orchestrator_v1.core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from jarvis_v1.ministral_task_compiler import encode_bounded_output
from jarvis_v1.vault_context import SourceDenied

ACTION = "propose_fix"
TEMPLATE = "propose-fix-v1"
MAX_SLICE_LINES = 60
MAX_PROMPT_CHARS = 5200
DENIED_PARTS = (".env", "credential", "secret", "token", "holdout", "vault", ".git", "PROTECTED")
KEYS = ("cause", "fix", "risks", "acceptance_tests")
SOURCE_KIND = "repo_slice"


class SliceDenied(SourceDenied):
    """A source refusal like any other: Orchestrator._run_local turns it into a BLOCKED task with a stable code, never an exception."""


def read_slices(repo_root, allowed_prefixes, slices):
    """[{path, start, end, text, sha256}] - confined to repo_root and to the allowed prefixes, bounded, no secrets by name."""
    root = Path(repo_root).resolve()
    out = []
    for item in slices:
        rel = str(item["path"]).replace("\\", "/")
        start, end = int(item["start"]), int(item["end"])
        if any(part.lower() in rel.lower() for part in DENIED_PARTS):
            raise SliceDenied("SLICE_DENIED_SENSITIVE_NAME")
        if not any(rel.startswith(p) for p in allowed_prefixes):
            raise SliceDenied("SLICE_OUTSIDE_AUTHORISED_PREFIXES")
        full = (root / rel).resolve()
        if root not in full.parents or not full.is_file():
            raise SliceDenied("SLICE_OUTSIDE_REPOSITORY")
        if not (1 <= start <= end) or end - start + 1 > MAX_SLICE_LINES:
            raise SliceDenied("SLICE_RANGE_INVALID")
        lines = full.read_text(encoding="utf-8", errors="replace").splitlines()[start - 1:end]
        text = "\n".join(lines)
        out.append({"path": rel, "start": start, "end": end, "text": text, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    return out


def _grounding(proposal, material):
    """Share of the backtick-quoted names in the CAUSE that occur in the material the model was shown. Only the diagnosis is checked: the fix
    and the tests legitimately quote NEW code that cannot be in the material (a first draft checked every field and penalised exactly that)."""
    quoted = {q.strip() for q in re.findall(r"`([^`\n]{2,80})`", str(proposal.get("cause", "")))}
    if not quoted:
        return 1.0, []
    missing = sorted(q for q in quoted if q not in material)
    return round(1 - len(missing) / len(quoted), 3), missing


def rubric(proposal, material, *, must_name):
    """The fixed acceptance rubric. `must_name`: tokens the acceptance tests must refer to (from the task, not from the model)."""
    checks = {}
    ok_schema = (isinstance(proposal, dict) and all(k in proposal for k in KEYS) and isinstance(proposal["cause"], str)
                 and isinstance(proposal["fix"], str) and isinstance(proposal["risks"], list) and isinstance(proposal["acceptance_tests"], list))
    checks["C1_schema"] = bool(ok_schema)
    if not ok_schema:
        return checks, {"grounding": None, "ungrounded": []}
    cause, fix = proposal["cause"], proposal["fix"]
    checks["C2_cause_names_str_path_and_with_name"] = bool(re.search(r"(?is)\bstr(ing)?\b.{0,80}path|path.{0,80}\bstr(ing)?\b", cause) and "with_name" in cause + fix)
    checks["C3_fix_is_actionable"] = bool(re.search(r"Path\(|pathlib|os\.path|convert|wrap", fix) and len(fix) >= 20)
    checks["C4_risks_listed"] = len(proposal["risks"]) >= 1 and all(isinstance(r, str) and len(r) >= 15 for r in proposal["risks"])
    tests = " ".join(map(str, proposal["acceptance_tests"]))
    checks["C5_acceptance_names_the_test"] = bool(proposal["acceptance_tests"]) and any(tok in tests for tok in must_name)
    share, missing = _grounding(proposal, material)
    checks["C6_grounded"] = share >= 0.8
    return checks, {"grounding": share, "ungrounded": missing}


class ProposeFixHandler(LocalTaskHandler):
    json_mode = True

    def __init__(self, repo_root, allowed_prefixes=("server/tests/", "server/orchestrator_v1/core/", "server/jarvis_v1/")):
        self.repo_root, self.allowed_prefixes = Path(repo_root), tuple(allowed_prefixes)

    # Orchestrator._run_local calls this right before build_prompt with an admission factory bound to THIS claim.
    def retrieve_with_admission(self, record, admit):
        principal = admit((SOURCE_KIND,))                      # identity DERIVED from the claim, bound to the one kind actually read
        principal.check(full=True)                             # still valid right now; this admission is useless for vault reads (kind not requested)
        params = record.get("action_params") or {}
        slices = read_slices(self.repo_root, self.allowed_prefixes, params["slices"])
        return {"slices": slices, "admission": {"proof_kind": principal.proof_kind, "task_id": principal.task_id, "proof_id": principal.proof_id}}

    def _material(self, record):
        params = record.get("action_params") or {}
        parts = [params.get("failure", "")]
        parts += ["[%s:%d-%d]\n%s" % (s["path"], s["start"], s["end"], s["text"]) for s in (record.get("retrieved") or {}).get("slices", [])]
        return "\n\n".join(parts)

    def build_prompt(self, task_record) -> str:
        return ("A NEXUS test fails. Use ONLY the material below. Find the cause, propose a fix, list its risks and the tests that would show it works.\n\n"
                + self._material(task_record)[:MAX_PROMPT_CHARS]
                + "\n\nReply with JSON {\"cause\": \"...\", \"fix\": \"...\", \"risks\": [\"...\"], \"acceptance_tests\": [\"...\"]} and no other text.")

    def verify(self, task_record, response_text) -> VerifyResult:
        params = task_record.get("action_params") or {}
        parsed = try_parse_json(response_text)
        checks, extra = rubric(parsed if isinstance(parsed, dict) else None, self._material(task_record), must_name=tuple(params.get("must_name") or ()))
        passed = all(checks.values())
        visible = {"checks": checks, **extra, "proposal": parsed if isinstance(parsed, dict) else None,
                   "summary": "Proposta conforme alla rubrica" if passed else "Proposta non conforme: " + ",".join(k for k, v in checks.items() if not v)}
        return VerifyResult(passed=passed, parsed_output=visible, errors=[] if passed else [visible["summary"]], is_logic_error=not passed)

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        out = dict(verify_result.parsed_output or {})
        out["sources"] = [{k: s[k] for k in ("path", "start", "end", "sha256")} for s in (task_record.get("retrieved") or {}).get("slices", [])]
        out["admission"] = (task_record.get("retrieved") or {}).get("admission")
        out["authority"] = "PRODUCER_RUBRIC_ONLY"          # a rubric pass is neither proof that the fix works nor an independent review
        return ApplyResult(artifacts_created=[encode_bounded_output(ACTION, task_record["task_id"], out)])


def manifest(task_id, owner_user, tenant_id="tenant-1"):
    from jarvis_v1.knowledge_cognitive import manifest as base
    m = base(task_id, owner_user, tenant_id)
    m.update(title="propose a fix", objective="propose a fix for a failing test from authorised slices", expected_artifacts=[TEMPLATE],
             success_criteria=["proposal satisfies the fixed rubric"], verifier="propose-rubric", estimated_runtime="5m",
             files_allowed=[], repo_scope="read-only")
    return m

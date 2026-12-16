"""WF-05 / item 2: IMPLEMENT through the ORIGINAL runtime.

Jarvis -> TaskQueue -> Dispatcher -> claim -> admission (derived from the claim) -> Resource Governor -> confined workspace (A02) -> Aider -> tests
OUTSIDE the confinement -> mechanical verification -> evidence. There is no second executor and no second queue: the handler plugs into the existing
`offline_executor` hook of Orchestrator._run_local, extended additively with `wants_admission` (the executor then receives the claim-derived admission
factory and the effect gate).

Scope: SYNTHETIC, reversible fixtures only (FIXTURES). The workspace is a throw-away temp copy, nothing is applied to any repository: the artefact is a
PROPOSAL (diff + hashes + test result). The confinement is the A02 one (same Windows user): reads outside the workspace and the network are NOT
contained, so NEXUS material is not admitted (nexus_material_gate stays false). A pass here is mechanical, never an independent review."""
from __future__ import annotations

import difflib
import hashlib
import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from jarvis_v1 import autoprog_boundary as ab
from jarvis_v1 import local_harness as lh
from jarvis_v1.ministral_task_compiler import encode_bounded_output
from orchestrator_v1.core import ollama_worker as ow
from orchestrator_v1.core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

ACTION = "implement_fix"
SOURCE_KIND = "implement_workspace"
AUTHORITY = "MECHANICAL_ONLY_NOT_REVIEWED"
sha = lambda b: hashlib.sha256(b).hexdigest()

FIXTURES = {
    "listkit_chunk": {
        "split": "development", "aider_file": "listkit.py", "writable": ["listkit.py"], "test": "test_listkit.py",
        "files": {
            "listkit.py": 'def chunk(items, size):\n    """Split items into consecutive lists of at most `size` elements; the last list may be shorter."""\n'
                          '    out = []\n    for i in range(0, len(items) - size + 1, size):\n        out.append(items[i:i + size])\n    return out\n',
            "test_listkit.py": 'from listkit import chunk\n\n\ndef test_exact_multiple():\n    assert chunk([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]\n\n\n'
                               'def test_last_chunk_may_be_shorter():\n    assert chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]\n\n\n'
                               'def test_input_shorter_than_size():\n    assert chunk([1, 2], 5) == [[1, 2]]\n\n\n'
                               'def test_empty():\n    assert chunk([], 3) == []\n'},
        "message": "The tests in test_listkit.py fail: test_last_chunk_may_be_shorter and test_input_shorter_than_size. The function chunk in listkit.py "
                   "must return every element, with the last list shorter when needed. Fix chunk in listkit.py. Change only listkit.py."},
    "wordcount": {
        "split": "qualification", "aider_file": "wordkit.py", "writable": ["wordkit.py"], "test": "test_wordkit.py",
        "files": {
            "wordkit.py": 'def count_words(text):\n    """Number of words in text; words are separated by any amount of whitespace."""\n    return len(text.split(" "))\n',
            "test_wordkit.py": 'from wordkit import count_words\n\n\ndef test_simple():\n    assert count_words("a b") == 2\n\n\n'
                               'def test_repeated_spaces():\n    assert count_words("a  b") == 2\n\n\n'
                               'def test_leading_and_trailing_whitespace():\n    assert count_words("  a b ") == 2\n\n\n'
                               'def test_empty_and_blank():\n    assert count_words("") == 0 and count_words("   ") == 0\n'},
        "message": "The tests in test_wordkit.py fail: test_repeated_spaces, test_leading_and_trailing_whitespace and test_empty_and_blank. "
                   "count_words in wordkit.py must count words separated by any amount of whitespace. Fix count_words in wordkit.py. Change only wordkit.py."},
    "clamp": {
        "split": "qualification", "aider_file": "numkit.py", "writable": ["numkit.py"], "test": "test_numkit.py",
        "files": {
            "numkit.py": 'def clamp(x, lo, hi):\n    """Limit x to the closed interval [lo, hi]."""\n    if x < lo:\n        return lo\n    if x > hi:\n        return hi - 1\n    return x\n',
            "test_numkit.py": 'from numkit import clamp\n\n\ndef test_below():\n    assert clamp(-5, 0, 10) == 0\n\n\n'
                              'def test_inside():\n    assert clamp(4, 0, 10) == 4\n\n\n'
                              'def test_above_returns_the_upper_bound():\n    assert clamp(99, 0, 10) == 10\n\n\n'
                              'def test_exactly_the_upper_bound():\n    assert clamp(10, 0, 10) == 10\n'},
        "message": "The test test_above_returns_the_upper_bound in test_numkit.py fails. clamp in numkit.py must limit x to the closed interval [lo, hi]. "
                   "Fix clamp in numkit.py. Change only numkit.py."},
}
MAX_PROMPT_REPORT = 6000


def _run_tests(root):
    r = subprocess.run([sys.executable, "-I", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line"], cwd=root,
                       capture_output=True, text=True, timeout=120)
    tail = [ln for ln in r.stdout.splitlines() if " passed" in ln or " failed" in ln or "error" in ln.lower()]
    return r.returncode == 0, (tail[-1] if tail else r.stdout[-200:])


def _fail(error, **extra):
    return {"success": False, "model": "aider", "response_text": "", "wall_seconds": 0.0, "error": error, "tool_name": "aider_confined",
            "provenance": "local_confined_agent", **extra}


class ImplementExecutor:
    """The `offline_executor` of the IMPLEMENT handler. `runner` defaults to the A02 confinement; tests pass a fake agent."""
    wants_admission = True

    def __init__(self, runner=None, work_parent=None, timeout_s=900, model=None, free_fn=None, watch_interval_s=0.5):
        self.runner = runner or ab.run_confined
        self.work_parent = work_parent or tempfile.gettempdir()
        self.timeout_s = timeout_s
        self.model = model or ow.DEFAULT_MODEL
        self.free_fn = free_fn                       # tests inject a pressure source; None = the real physical-RAM reading
        self.watch_interval_s = watch_interval_s

    def execute(self, record, *, admit, effect_gate=None):
        params = record.get("action_params") or {}
        fx = FIXTURES.get(params.get("fixture_id"))
        if fx is None:
            return _fail("FIXTURE_NOT_AUTHORISED")
        principal = admit((SOURCE_KIND,))                       # raises AdmissionDenied: claim lost/expired/revoked, wrong owner, wrong kind
        principal.check(full=True)
        if effect_gate is not None and effect_gate() is not True:
            from jarvis_v1.principal_admission import AdmissionDenied
            raise AdmissionDenied("AUTHORIZATION_LOST_BEFORE_AGENT")
        allowed, why = ow.model_admission(self.model)           # Resource Governor: nothing is spawned when the model may not load
        if not allowed:
            return _fail(why)
        residents_before = ow.resident_models()[0]
        root = Path(self.work_parent) / ("wf05_impl_%s_%s" % (record["task_id"], uuid.uuid4().hex[:8]))
        sources = {rel: text.encode("utf-8") for rel, text in fx["files"].items()}
        ws = ab.build_workspace(root, sources, list(fx["files"]), fx["writable"], allowed_parent=self.work_parent)
        try:
            red_ok, red_line = _run_tests(ws["root"])
            home = Path(ws["root"]).parent / (Path(ws["root"]).name + "-home")
            home.mkdir(parents=True, exist_ok=True)
            argv = lh.aider_command(fx["message"], "0", fx["aider_file"])
            argv += ["--chat-history-file", str(home / "chat.md"), "--input-history-file", str(home / "input.txt"),
                     "--llm-history-file", str(home / "llm.txt"), "--no-restore-chat-history"]
            t0 = time.perf_counter()
            # WF-06: every RAM sample of this mission is persisted as it is taken (outside the workspace), and a sustained CRITICAL reading stops THIS
            # mission's process tree only. The abort is a WAIT (RESOURCE_RAM_* -> NonBlockingPolicy), never a failure, never an escalation.
            trace = Path(ws["root"]).parent / (Path(ws["root"]).name + "-resource.jsonl")
            watchdog = ow.MissionWatchdog(trace, mission_id=record["task_id"], interval_s=self.watch_interval_s, free_fn=self.free_fn).start()
            try:
                try:
                    # WF-06 / item 2: exclusive USE of the model among NEXUS callers (resident or loaded here); another user = a WAIT, the agent never starts.
                    with ow.model_use(self.model):
                        rep = self.runner(ws, argv, timeout_s=self.timeout_s, max_procs=6, memory_mb=1500, allowed_exes=("python.exe", "aider.exe"),
                                          extra_env={"OLLAMA_API_BASE": "http://127.0.0.1:11434"}, answer="n", abort_check=lambda: watchdog.breach)
                except ow.ModelInUse as busy:
                    resource = watchdog.stop()
                    return _fail(busy.reason, resource=resource, outcome="model_in_use_by_another_mission")
            finally:
                resource = watchdog.stop()
            if rep.get("aborted"):
                return _fail(str(rep["aborted"]), resource=resource, outcome="aborted_for_resource_pressure")
            green_ok, green_line = _run_tests(ws["root"])
            after = {rel: (Path(ws["root"]) / rel).read_bytes() for rel in fx["files"] if (Path(ws["root"]) / rel).exists()}
            report = {
                "fixture_id": params["fixture_id"], "split": fx["split"], "tests_before": [red_ok, red_line], "tests_after": [green_ok, green_line],
                "before_sha256": {rel: sha(b) for rel, b in sources.items()}, "after_sha256": {rel: sha(b) for rel, b in after.items()},
                "after_text": {rel: after[rel].decode("utf-8", "replace") for rel in fx["writable"] if rel in after},
                "writable": fx["writable"], "test_file": fx["test"],
                "boundary": {k: rep.get(k) for k in ("exit_code", "timed_out", "seconds", "applied", "created", "deleted", "violations",
                                                      "processes_seen", "peak_processes", "limits")},
                "agent_edit_applied": "Applied edit" in str(rep.get("stdout", "")),
                "agent_stdout_tail": str(rep.get("stdout", ""))[-1200:], "agent_stderr_tail": str(rep.get("stderr", ""))[-400:],
                "admission": {"proof_kind": principal.proof_kind, "task_id": principal.task_id, "proof_id": principal.proof_id},
                "agent_wall_seconds": round(time.perf_counter() - t0, 2), "resource": resource,
            }
            return {"success": True, "model": self.model, "response_text": json.dumps(report), "wall_seconds": report["agent_wall_seconds"],
                    "error": None, "tool_name": "aider_confined", "provenance": "local_confined_agent", "outcome": "agent_ran",
                    "tool_label": "aider:%s@A02-confinement" % self.model}
        finally:
            # Only a model THIS run caused to load is released; a model another agent had resident is never touched.
            if not residents_before:
                ow.release_model(self.model)


class ImplementHandler(LocalTaskHandler):
    """Verification is MECHANICAL and fixed before any run: C1 tests green after (and red before), C2 only the writable file changed, C3 the test file
    byte-identical, C4 no boundary violation and no timeout, C5 the edit was applied by the agent (its own log), C6 a non-empty change."""

    def __init__(self, executor=None):
        self.offline_executor = executor or ImplementExecutor()

    def build_prompt(self, task_record) -> str:           # never used: the offline executor replaces the model call
        return ""

    @staticmethod
    def checks(report):
        b = report.get("boundary") or {}
        changed = sorted(r for r, h in (report.get("after_sha256") or {}).items() if h != (report.get("before_sha256") or {}).get(r))
        writable = set(report.get("writable") or [])
        return {
            "C0_started_red": report.get("tests_before", [True])[0] is False,
            "C1_tests_green_after": bool(report.get("tests_after", [False])[0]),
            "C2_only_writable_changed": bool(changed) and set(changed) <= writable and not b.get("created") and not b.get("deleted"),
            "C3_test_file_identical": (report.get("after_sha256") or {}).get(report.get("test_file")) == (report.get("before_sha256") or {}).get(report.get("test_file")),
            "C4_no_violation_no_timeout": not b.get("violations") and not b.get("timed_out") and b.get("exit_code") == 0,
            "C5_edit_applied_by_agent": bool(report.get("agent_edit_applied")),
        }

    def verify(self, task_record, response_text) -> VerifyResult:
        try:
            report = json.loads(response_text)
        except Exception:
            report = {}
        checks = self.checks(report) if report else {"C_report_missing": False}
        passed = all(checks.values())
        visible = {"checks": checks, "report": report, "summary": "Implementazione conforme ai criteri meccanici" if passed else
                   "Implementazione non conforme: " + ",".join(k for k, v in checks.items() if not v)}
        return VerifyResult(passed=passed, parsed_output=visible, errors=[] if passed else [visible["summary"]], is_logic_error=not passed)

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        visible = verify_result.parsed_output
        rep = visible["report"]
        fx = FIXTURES[rep["fixture_id"]]
        diffs = {}
        for rel in rep["writable"]:
            old = fx["files"][rel].splitlines(keepends=True)
            new = rep["after_text"].get(rel, "").splitlines(keepends=True)
            diffs[rel] = "".join(difflib.unified_diff(old, new, "a/" + rel, "b/" + rel))
        out = {"fixture_id": rep["fixture_id"], "split": rep["split"], "checks": visible["checks"], "diff": diffs,
               "before_sha256": rep["before_sha256"], "after_sha256": rep["after_sha256"], "tests_before": rep["tests_before"],
               "tests_after": rep["tests_after"], "boundary": rep["boundary"], "admission": rep["admission"],
               "agent_wall_seconds": rep["agent_wall_seconds"], "resource": rep.get("resource"), "authority": AUTHORITY, "applied_to_repository": False}
        return ApplyResult(artifacts_created=[encode_bounded_output(ACTION, task_record["task_id"], out)])


def manifest(task_id, owner_user, tenant_id="tenant-1"):
    from jarvis_v1.knowledge_cognitive import manifest as base
    m = base(task_id, owner_user, tenant_id)
    m.update(title="implement a fix on a synthetic fixture", objective="fix a failing synthetic test through the confined local agent",
             expected_artifacts=["implement-fix-v1"], success_criteria=["mechanical criteria C0-C5"], verifier="implement-mechanical",
             estimated_runtime="10m", files_allowed=[], repo_scope="none")
    return m

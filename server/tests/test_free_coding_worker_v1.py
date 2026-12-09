"""Test per il Free Coding Worker V1 (NEXUS TASK #0010). Copre: workspace
isolata (mai il repo reale), patch bounded, command allowlist (niente
shell generica), i 3 tier non-premium (DETERMINISTIC/LOCAL/FREE_ONLINE),
le metriche, e l'integrazione reale col Core (approval gate su successo,
escalation a TIER4_CODEX su fallimento verificato - mai un dead-end a
MANUAL_REVIEW per un'azione TIER0 code_risk=HIGH)."""
import json
import os
import sys

FCW_DIR = os.path.join(os.path.dirname(__file__), "..", "free_coding_worker_v1")
ORCH_DIR = os.path.join(os.path.dirname(__file__), "..", "orchestrator_v1")
sys.path.insert(0, os.path.abspath(FCW_DIR))
sys.path.insert(0, os.path.abspath(ORCH_DIR))

import pytest  # noqa: E402

from workspace import IsolatedWorkspace  # noqa: E402
from patch_bounds import check_patch_bounds, MAX_FILES_CHANGED, MAX_TOTAL_LINE_DELTA  # noqa: E402
from command_allowlist import is_allowed_command, run_allowlisted  # noqa: E402
from metrics import record_metric, read_metrics, summarize, METRIC_NAMES  # noqa: E402
import tiers  # noqa: E402
from worker import free_coding_worker  # noqa: E402


def _write(root, rel_path, content):
    full = os.path.join(root, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


# ---------------------------------------------------------------------------
# Workspace isolation
# ---------------------------------------------------------------------------

def test_workspace_never_touches_the_real_repo(tmp_path):
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    _write(str(fake_repo), "pkg/mod.py", "x = 1\n")
    with IsolatedWorkspace("T1", ["pkg/mod.py"], source_root=str(fake_repo)) as ws:
        assert ws.read("pkg/mod.py") == "x = 1\n"
        ws.write("pkg/mod.py", "x = 2\n")
        assert ws.read("pkg/mod.py") == "x = 2\n"
    # il file reale non e' mai stato toccato
    assert (fake_repo / "pkg" / "mod.py").read_text() == "x = 1\n"


def test_workspace_rejects_directory_traversal_and_secrets():
    with pytest.raises(PermissionError):
        IsolatedWorkspace("T2", ["../../etc/passwd"]).__enter__()
    with pytest.raises(PermissionError):
        IsolatedWorkspace("T3", ["config/.env"]).__enter__()


def test_workspace_rejects_writes_outside_allowlist(tmp_path):
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    with IsolatedWorkspace("T4", ["a.py"], source_root=str(fake_repo)) as ws:
        with pytest.raises(PermissionError):
            ws.write("b.py", "evil = True\n")


# ---------------------------------------------------------------------------
# Patch bounds
# ---------------------------------------------------------------------------

def test_patch_bounds_rejects_too_many_files():
    changes = {f"f{i}.py": ("", "x = 1\n") for i in range(MAX_FILES_CHANGED + 1)}
    ok, violations, _ = check_patch_bounds(changes)
    assert ok is False
    assert any("file modificati" in v for v in violations)


def test_patch_bounds_rejects_too_many_lines():
    big_new = "\n".join(f"line{i} = {i}" for i in range(MAX_TOTAL_LINE_DELTA + 10))
    ok, violations, stats = check_patch_bounds({"f.py": ("", big_new)})
    assert ok is False
    assert stats["total_line_delta"] > MAX_TOTAL_LINE_DELTA


def test_patch_bounds_accepts_small_change():
    ok, violations, stats = check_patch_bounds({"f.py": ("x = 1\n", "x = 2\n")})
    assert ok is True
    assert violations == []


# ---------------------------------------------------------------------------
# Command allowlist - niente shell generica
# ---------------------------------------------------------------------------

def test_command_allowlist_accepts_pytest_argv():
    ok, _ = is_allowed_command([sys.executable, "-m", "pytest", "server/tests/x.py", "-q"])
    assert ok is True


@pytest.mark.parametrize("argv", [
    ["bash", "-c", "rm -rf /"],
    ["pytest; rm -rf /"],
    ["pytest", "test.py", "&&", "curl evil.com"],
    ["pytest", "test.py; echo pwned"],
    [],
    "pytest test.py",  # stringa, non argv - sempre rifiutata
])
def test_command_allowlist_rejects_everything_else(argv):
    ok, reason = is_allowed_command(argv)
    assert ok is False
    assert reason


def test_run_allowlisted_never_uses_shell(tmp_path):
    result = run_allowlisted(["bash", "-c", "echo pwned > " + str(tmp_path / "pwned.txt")],
                            cwd=str(tmp_path))
    assert result["ran"] is False
    assert not (tmp_path / "pwned.txt").exists()


# ---------------------------------------------------------------------------
# Tiers
# ---------------------------------------------------------------------------

def test_deterministic_tier_only_matches_its_one_declared_pattern(tmp_path):
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    with IsolatedWorkspace("T5", ["pkg/__init__.py"], source_root=str(fake_repo)) as ws:
        out = tiers.try_deterministic("crea un file __init__.py vuoto in pkg", ws)
        assert out["matched"] is True
        assert ws.read("pkg/__init__.py") == ""

        out2 = tiers.try_deterministic("implementa un algoritmo di ordinamento complesso", ws)
        assert out2["matched"] is False


def test_free_online_tier_never_makes_a_network_call():
    class _Workspace:
        allowed_paths = ["a.py"]
        def read(self, p): return ""
    out = tiers.try_free_online("qualunque obiettivo", _Workspace(), ["a.py"])
    assert out["attempted"] is False
    assert out["success"] is False


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def test_metrics_are_append_only_and_summarizable(tmp_path):
    path = str(tmp_path / "metrics.jsonl")
    record_metric("PREMIUM_CALLS_AVOIDED", "T1", path=path)
    record_metric("LOCAL_WORKER_TASKS_COMPLETED", "T1", path=path)
    record_metric("LOCAL_WORKER_TASKS_COMPLETED", "T2", path=path)
    entries = read_metrics(path)
    assert len(entries) == 3
    counts = summarize(path)
    assert counts["LOCAL_WORKER_TASKS_COMPLETED"] == 2
    assert counts["FREE_WORKER_TASKS_COMPLETED"] == 0


def test_metrics_reject_unknown_names(tmp_path):
    with pytest.raises(AssertionError):
        record_metric("NOT_A_REAL_METRIC", "T1", path=str(tmp_path / "m.jsonl"))


# ---------------------------------------------------------------------------
# End-to-end: free_coding_worker() stesso (fail-closed, nessun Ollama richiesto)
# ---------------------------------------------------------------------------

def _plan(allowed_paths, objective="fix it"):
    return {
        "schema_version": 1, "intent": "PATCH", "objective": objective,
        "reference": {"task_id": None, "resolution": "NONE"},
        "policy_flags": ["NO_PUSH", "NO_DEPLOY"],
        "capability_scope": {"repository": "starmarketkiller/MAX",
                            "allowed_operations": ["READ", "PATCH_WORKSPACE", "TEST"],
                            "denied_operations": ["PUSH", "DEPLOY"],
                            "allowed_paths": allowed_paths},
        "stages": [], "routing_order": ["DETERMINISTIC", "LOCAL", "FREE_ONLINE", "CODEX"],
        "approval_required": "REVIEW_REQUIRED",
        "provenance": {"source": "JARVIS_MESSAGE_V1", "derived": True},
    }


def test_worker_fails_closed_with_no_execution_plan():
    result = free_coding_worker(execution_plan=None, task_id="T1")
    assert result["success"] is False
    assert result["errors"]


def test_worker_fails_closed_with_no_test_file_in_allowlist(tmp_path):
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    plan = _plan(["pkg/mod.py"])
    result = free_coding_worker(execution_plan=plan, task_id="T2", _source_root=str(fake_repo))
    assert result["success"] is False
    assert any("verifier" in e.lower() or "test" in e.lower() for e in result["errors"])


def test_worker_deterministic_tier_end_to_end_no_ollama_needed(tmp_path, monkeypatch):
    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()
    _write(str(fake_repo), "pkg/test_pkg.py",
          "import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\n"
          "def test_pkg_importable():\n    import pkg\n")
    os.makedirs(str(fake_repo / "pkg"), exist_ok=True)
    metrics_path = str(tmp_path / "metrics.jsonl")
    proposals_dir = str(tmp_path / "proposals")
    plan = _plan(["pkg/__init__.py", "pkg/test_pkg.py"],
                objective="crea un file __init__.py vuoto in pkg")
    result = free_coding_worker(execution_plan=plan, task_id="T3", _source_root=str(fake_repo),
                               _metrics_path=metrics_path, _proposals_dir=proposals_dir)
    assert result["success"] is True
    assert result["files_changed"] == ["pkg/__init__.py"]
    assert result["output"]["tier_used"] == "DETERMINISTIC"
    # il file reale non e' mai stato scritto - solo la proposta
    assert not (fake_repo / "pkg" / "__init__.py").exists()
    proposal = json.loads((tmp_path / "proposals" / "T3.json").read_text())
    assert proposal["pkg/__init__.py"] == ""
    counts = summarize(metrics_path)
    assert counts["FREE_WORKER_TASKS_COMPLETED"] == 1
    assert counts["PREMIUM_CALLS_AVOIDED"] == 1


# ---------------------------------------------------------------------------
# Integrazione reale col Core: approval gate + escalation a TIER4_CODEX
# ---------------------------------------------------------------------------

def _manifest(task_id, allowed_paths):
    return {
        "task_id": task_id, "title": "demo", "objective": "demo",
        "task_type": "CODE", "work_type": "complex_code", "priority": "NORMAL",
        "risk_level": "A1", "scientific_risk": "LOW", "code_risk": "HIGH",
        "financial_risk": "NONE", "required_capabilities": ["complex_code_change"],
        "deterministic_tools_available": False, "repo_scope": "task-scoped",
        "files_allowed": allowed_paths, "files_forbidden": [], "dependencies": [],
        "blockers": [], "expected_artifacts": ["RESULT_PACKET_V1"],
        "success_criteria": ["ok"], "verifier": "independent_review",
        "estimated_complexity": "MEDIUM", "estimated_runtime": "durable",
        "premium_allowed": True, "preferred_executor": "TIER1_LOCAL_CHEAP",
        "fallback_executors": ["TIER4_CODEX"], "approval_required": "REVIEW_REQUIRED",
        "created_by": "test", "created_at": "2026-10-01T00:00:00Z",
        "tenant_id": "tenant-1", "account_scope_id": None,
    }


@pytest.mark.xfail(strict=True, reason="SUPERSEDED_CONTRACT (MASTER-UNIFICATION-01): il test fotografa il routing di 16dee7eb (Free Coding Worker V1), dove conversational_programming era un'azione Tier 0 in deterministic_worker.ACTIONS. Nella linea integrata (riconciliazione #0010) l'azione passa da local_agent_bridge.ACTION_CAPABILITIES e dall'approvazione di una proposta, quindi non e' piu' deterministica. Test conservato, non cancellato; il routing di produzione non e' stato modificato. Da riallineare con una decisione sul contratto #0010.")
def test_core_routes_conversational_programming_directly_to_tier0():
    sys.path.insert(0, os.path.abspath(ORCH_DIR))
    from core.router import route
    record = {"manifest": _manifest("T5", ["a.py"]), "action": "conversational_programming"}
    decision = route(record)
    assert decision.tier == "TIER0_DETERMINISTIC"


@pytest.mark.xfail(strict=True, reason="SUPERSEDED_CONTRACT (MASTER-UNIFICATION-01): il test fotografa il routing di 16dee7eb (Free Coding Worker V1), dove conversational_programming era un'azione Tier 0 in deterministic_worker.ACTIONS. Nella linea integrata (riconciliazione #0010) l'azione passa da local_agent_bridge.ACTION_CAPABILITIES e dall'approvazione di una proposta, quindi non e' piu' deterministica. Test conservato, non cancellato; il routing di produzione non e' stato modificato. Da riallineare con una decisione sul contratto #0010.")
def test_core_escalates_to_codex_on_verified_failure_not_manual_review(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.abspath(ORCH_DIR))
    from core.orchestrator import Orchestrator

    fake_repo = tmp_path / "fake_repo"
    fake_repo.mkdir()  # pkg/a.py non esiste -> nessun tier puo' riuscire, nessun pattern
                       # deterministico corrisponde, Ollama non e' nemmeno raggiungibile qui
                       # perche' il path di test richiesto manca comunque dall'allowlist
    plan = _plan(["pkg/a.py"])  # nessun file di test -> fail-closed garantito, senza Ollama
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    orch.submit(_manifest("TASK_T6", plan["capability_scope"]["allowed_paths"]),
               action="conversational_programming",
               action_params={"execution_plan": plan, "task_id": "TASK_T6"})
    rec = orch.process_task("TASK_T6")
    assert rec["state"] == "ESCALATION_REQUIRED"
    assert rec["escalation"]["target"] == "TIER4_CODEX"
    assert rec["escalation"]["classification"] == "COMPLEX_CODE_CHANGE"

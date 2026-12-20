"""Gate before executing generated code: (1) static AST policy, (2) AppContainer confinement QUALIFIED on this
machine (six measured properties of jarvis_v1.autoprog_sandbox.qualify, all must hold), (3) execution of the
deterministic tests inside a fresh AppContainer with Job Object limits. No generated code runs on the host."""
import os
import uuid
import ast
import hashlib
import json
import time
from pathlib import Path

from jarvis_v1 import autoprog_sandbox as sb
from jarvis_v1.recovery_journal import recover_record
from orchestrator_v1.core import identity_lock as il

from . import common

QUAL_MAX_AGE_S = 12 * 3600
ALWAYS_ALLOWED = {"typing", "__future__"}          # annotations only; no runtime capability
_FORBIDDEN_NAMES = {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "input",
                    "breakpoint", "getattr", "setattr", "delattr", "memoryview", "exit", "quit"}


def static_policy(code, allowed_imports):
    """Returns list of violations (empty = acceptable). Defense in depth only; confinement is the boundary."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return ["SYNTAX_ERROR:%s:%s" % (e.lineno, e.msg)]
    bad = []
    allowed_imports = set(allowed_imports) | ALWAYS_ALLOWED
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in allowed_imports:
                    bad.append("IMPORT:" + a.name)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in allowed_imports or node.level:  # noqa: E501
                bad.append("IMPORT_FROM:%s" % node.module)
        elif isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            bad.append("NAME:" + node.id)
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            bad.append("DUNDER_ATTR:" + node.attr)
    return sorted(set(bad))


def _sandbox_code_sha():
    return hashlib.sha256(Path(sb.__file__).read_bytes()).hexdigest()


def qualification(force=False):
    """Cached qualification; re-measured when older than 12 h, when forced, or when the sandbox code changed."""
    path = common.state_dir() / "confinement_qualification.json"
    cached = common.read_json(path)
    if (not force and cached and cached.get("sandbox_sha256") == _sandbox_code_sha()
            and time.time() - cached.get("measured_epoch", 0) < QUAL_MAX_AGE_S):
        return cached
    parent = common.state_dir() / "sandbox" / ("qual-" + time.strftime("%Y%m%d-%H%M%S"))
    t0 = time.time()
    try:
        out = sb.qualify(parent, max_procs=4)
        result = {"all_six": bool(out.get("all_six")), "detail": out}
    except Exception as e:  # noqa: BLE001 - a failure to measure is a refusal
        result = {"all_six": False, "error": "%s:%s" % (type(e).__name__, str(e)[:200])}
    result.update({"measured_at": common.now_iso(), "measured_epoch": time.time(), "seconds": round(time.time() - t0, 1),
                   "sandbox_sha256": _sandbox_code_sha()})
    common.atomic_write_json(path, result)
    common.append_jsonl(common.state_dir() / "confinement_history.jsonl",
                        {k: result[k] for k in ("measured_at", "all_six", "seconds", "sandbox_sha256")})
    return result


RUNNER = r'''import json, os, sys, unittest, io
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
buf = io.StringIO()
suite = unittest.defaultTestLoader.loadTestsFromName("acceptance_tests")
res = unittest.TextTestRunner(stream=buf, verbosity=2).run(suite)
fails = [{"test": str(t), "trace": tr[-700:]} for t, tr in res.failures + res.errors]
print(buf.getvalue()[-2500:])
print(json.dumps({"tests_run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors), "details": fails[:8]}))
'''


# ------------------------------------------------------------------ journaled container runs (reuses AWC15 recovery_journal)
def _journal_root():
    p = common.state_dir() / "sandbox_journal"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _installation_id():
    p = common.state_dir() / "installation_id"
    if not p.exists():
        p.write_text(uuid.uuid4().hex, encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


def _journal_open(box):
    eid = uuid.uuid4().hex
    rec = {"execution_id": eid, "state": "ACTIVE", "pid": os.getpid(), "installation": _installation_id(),
           "base": str(box["base"]), "profile": box["profile"], "sid_text": box["sid_text"], "opened_at": common.now_iso()}
    common.atomic_write_json(_journal_root() / (eid + ".json"), rec)
    return eid


def _journal_close(eid):
    p = _journal_root() / (eid + ".json")
    rec = common.read_json(p, {})
    rec.update({"state": "DONE", "closed_at": common.now_iso()})
    common.atomic_write_json(p, rec)


def _inspect(rec):
    from pathlib import Path as _P
    base = _P(rec.get("base", ""))
    sup = il.process_state(rec.get("pid"))
    return {"supervisor_state": "DEAD" if sup == il.DEAD else sup,
            "worker_state": "DEAD" if sup == il.DEAD else "UNKNOWN",      # KILL_ON_JOB_CLOSE: the container dies with its supervisor
            "jail_absent": not base.exists(), "grant_absent": not base.exists(),
            "profile_absent_or_retained": not sb.profile_exists(rec.get("sid_text", "")) if rec.get("sid_text") else True}


def _attest(rec, current):
    return rec.get("installation") == _installation_id() and str(rec.get("base", "")).startswith(str(common.state_dir() / "sandbox"))


def _cleanup(rec):
    import shutil
    from pathlib import Path as _P
    base = _P(rec["base"])

    def onerr(func, path, exc):
        try:
            os.chmod(path, 0o666)
            func(path)
        except OSError:
            pass
    if base.exists():
        shutil.rmtree(base, onerror=onerr)
    shutil.rmtree(base.parent / (base.name + "-logs"), ignore_errors=True)
    sb._user.DeleteAppContainerProfile(rec["profile"])


def recover_leftovers():
    """Crash recovery for container runs whose supervisor died: removes folders, ACL grants and the AppContainer profile
    through the AWC15 recovery transaction (identity lock, owner attestation, verified cleanup, atomic persistence)."""
    out = []
    for p in sorted(_journal_root().glob("*.json")):
        rec = common.read_json(p, {})
        if rec.get("state") not in ("ACTIVE", "CLEANING", "RECOVERY_BLOCKED"):
            continue
        if il.process_state(rec.get("pid")) != il.DEAD:
            continue                                  # supervisor alive or unknown: never recovered (fail-closed)
        try:
            res = recover_record(_journal_root(), rec["execution_id"], attest_owner=_attest, inspect=_inspect, cleanup=_cleanup)
        except Exception as e:  # noqa: BLE001
            res = {"state": "RECOVERY_BLOCKED", "reason": "%s:%s" % (type(e).__name__, str(e)[:80])}
        out.append({"execution_id": rec["execution_id"], **res})
    return out


def _run_box(sources, args, *, timeout_s, extra_env=None):
    qual = qualification()
    if not qual.get("all_six"):
        return None, {"refused": "CONFINEMENT_NOT_QUALIFIED"}, qual
    parent = common.state_dir() / "sandbox"
    parent.mkdir(parents=True, exist_ok=True)
    box = sb.prepare(parent, sources, list(sources), [], allow_temporary_profile=True)
    eid = _journal_open(box)
    try:
        rep = sb.run_in_appcontainer(box, args, timeout_s=timeout_s, max_procs=2, memory_mb=512,
                                     extra_env=dict({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}, **(extra_env or {})))
    finally:
        clean = sb.cleanup(box)
        _journal_close(eid)
    rep["cleanup"] = clean
    rep["journal_execution_id"] = eid
    return rep, None, qual


def run_oracle(module, code, vectors, *, timeout_s=40):
    """Independent oracle: expected values stay in the parent; only inputs enter the container."""
    from . import oracle as orc
    sources = {module + ".py": code.encode(), "oracle_probe.py": orc.PROBE.encode(),
               "oracle_inputs.json": json.dumps(orc.inputs_only(vectors)).encode()}
    rep, refused, qual = _run_box(sources, ["-I", "-B", "oracle_probe.py"], timeout_s=timeout_s)
    if refused:
        return {"executed": False, "passed": False, **refused}
    observed = None
    for line in reversed(rep["stdout"].splitlines()):
        if line.startswith("ORACLE_OUTPUT "):
            try:
                observed = json.loads(line[len("ORACLE_OUTPUT "):])
            except ValueError:
                observed = None
            break
    ok, bad = orc.compare(vectors, observed) if observed is not None else (False, [{"why": "NO_OUTPUT"}])
    passed = ok and not rep["timed_out"] and not rep["violations"]
    return {"executed": True, "passed": passed, "cases": len(vectors["cases"]), "mismatches": len(bad), "mismatch_detail": bad[:20],
            "violations": rep["violations"], "timed_out": rep["timed_out"], "stderr_tail": rep["stderr"][-600:],
            "code_sha256": common.sha256_text(code), "vectors_sha256": common.sha256_text(json.dumps(vectors, sort_keys=True)),
            "journal_execution_id": rep["journal_execution_id"], "cleanup": rep["cleanup"]}


def run_tests(module, code, tests_code, *, timeout_s=40):
    """Execute acceptance tests against `code` inside a qualified AppContainer. Never on the host."""
    qual = qualification()
    sources = {module + ".py": code.encode(), "acceptance_tests.py": tests_code.encode(), "run_acceptance.py": RUNNER.encode()}
    t0 = time.time()
    rep, refused, _q = _run_box(sources, ["-I", "-B", "run_acceptance.py"], timeout_s=timeout_s)
    if refused:
        return {"executed": False, "passed": False, **refused}
    clean = rep["cleanup"]
    summary = None
    for line in reversed(rep["stdout"].strip().splitlines()):
        try:
            summary = json.loads(line)
            break
        except ValueError:
            continue
    passed = bool(summary) and rep["exit_code"] == 0 and not rep["timed_out"] and not rep["violations"] \
        and summary["tests_run"] > 0 and summary["failures"] == 0 and summary["errors"] == 0
    return {"executed": True, "passed": passed, "summary": summary, "exit_code": rep["exit_code"], "timed_out": rep["timed_out"],
            "violations": rep["violations"], "seconds": round(time.time() - t0, 2), "limits": rep["limits"],
            "stdout_tail": rep["stdout"][-2500:], "stderr_tail": rep["stderr"][-1200:], "cleanup": clean,
            "code_sha256": common.sha256_text(code), "tests_sha256": common.sha256_text(tests_code),
            "confinement": {"qualified_at": qual.get("measured_at"), "all_six": True, "levels": rep.get("levels")}}

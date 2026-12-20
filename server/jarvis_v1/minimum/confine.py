"""Gate before executing generated code: (1) static AST policy, (2) AppContainer confinement QUALIFIED on this
machine (six measured properties of jarvis_v1.autoprog_sandbox.qualify, all must hold), (3) execution of the
deterministic tests inside a fresh AppContainer with Job Object limits. No generated code runs on the host."""
import ast
import hashlib
import json
import time
from pathlib import Path

from jarvis_v1 import autoprog_sandbox as sb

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


def run_tests(module, code, tests_code, *, timeout_s=40):
    """Execute acceptance tests against `code` inside a qualified AppContainer. Never on the host."""
    qual = qualification()
    if not qual.get("all_six"):
        return {"executed": False, "refused": "CONFINEMENT_NOT_QUALIFIED", "qualification": qual.get("error") or "probes failed"}
    parent = common.state_dir() / "sandbox"
    parent.mkdir(parents=True, exist_ok=True)
    sources = {module + ".py": code.encode(), "acceptance_tests.py": tests_code.encode(), "run_acceptance.py": RUNNER.encode()}
    box = sb.prepare(parent, sources, list(sources), [], allow_temporary_profile=True)
    t0 = time.time()
    try:
        rep = sb.run_in_appcontainer(box, ["-I", "-B", "run_acceptance.py"], timeout_s=timeout_s, max_procs=2, memory_mb=512,
                                     extra_env={"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    finally:
        clean = sb.cleanup(box)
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

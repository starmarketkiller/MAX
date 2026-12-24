"""Bounded OAC-01 demonstration: two-child mission, next eligible mission, real local inference, isolated state."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

from test_oac01 import ADD_ORACLE, ADD_REF, ADD_TESTS, SUB_ORACLE, SUB_REF, SUB_TESTS, child, dag_spec  # noqa: E402


def main():
    out = Path(os.environ.get("OAC_DEMO_OUT") or (Path(tempfile.gettempdir()) / "oac01_demo"))
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state"
    repo = out / "repo"
    if state.exists():
        shutil.rmtree(state)
    if repo.exists():
        shutil.rmtree(repo)
    state.mkdir()
    repo.mkdir()
    os.environ["NEXUS_MIN_STATE"] = str(state)
    os.environ["NEXUS_MIN_REPO"] = str(repo)
    g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=oac", "-c", "user.email=oac@local"] + list(a),
                                  capture_output=True, text=True)
    g("init", "-q")
    (repo / "README").write_text("oac demo\n", encoding="utf-8")
    g("add", "README")
    g("commit", "-q", "-m", "init")

    import importlib
    from jarvis_v1.minimum import auth, delegation, loop, oracle
    importlib.reload(loop)
    cat = state / "missions"
    shutil.copytree(loop.CATALOG_DIR, cat)
    loop.CATALOG_DIR = cat
    oracle.ORACLE_DIR = cat / "oracles"
    inbox = cat / "factory_inbox"
    inbox.mkdir(exist_ok=True)
    oracle_inbox = cat / "oracle_inbox"
    oracle_inbox.mkdir(exist_ok=True)

    def _split_oracle(spec):
        body = json.loads(json.dumps(spec))
        kids = body.get("children") or [body]
        for ch in kids:
            cases = ch.pop("oracle_cases", None)
            ch.pop("oracle_source", None)
            oid = ch.get("microtask_id") or body["mission_id"]
            if cases:
                from jarvis_v1.minimum import mission_factory
                from jarvis_v1.minimum import auth
                token = auth.new_session("127.0.0.1", "oac01-demo")
                sealed = mission_factory.seal_oracle({
                    "mission_id": body["mission_id"], "oracle_id": oid, "module": ch["module"],
                    "function": ch["function"],
                    "tests_sha256": __import__("hashlib").sha256(ch["tests"].encode()).hexdigest(),
                    "cases": cases}, session_token=token)
                (oracle_inbox / (oid + ".json")).write_text(json.dumps(sealed), encoding="utf-8")
        if not body.get("children"):
            body.pop("oracle_cases", None)
            body.pop("oracle_source", None)
        return body

    first = dag_spec()
    first["integration_authorized"] = True
    second = {"mission_id": "OAC-002", "title": "Funzione add_one", "goal": "Utility add_one", "module": "add1b",
              "function": "add_one", "signature": "add_one(x: int) -> int",
              "rules": ["x non int -> TypeError", "bool non e' int: type(x) is int"],
              "algorithm": ["controlla il tipo"], "allowed_imports": [], "tests": ADD_TESTS.replace("add1", "add1b"),
              "reference": ADD_REF, "oracle_cases": ADD_ORACLE, "oracle_source": "oac01-independent-fixture",
              "integration_authorized": True, "tags": ["engineering"]}
    (inbox / "OAC-001.json").write_text(json.dumps(_split_oracle(first)), encoding="utf-8")
    (inbox / "OAC-002.json").write_text(json.dumps(_split_oracle(second)), encoding="utf-8")
    token = auth.new_session("127.0.0.1", "oac-demo")
    rec = delegation.issue(token, {
        "objectives": ["utility affidabili", "add_one", "sub_one"], "departments": ["engineering"],
        "tools": ["local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "knowledge", "mission_factory", "team_exchange"],
        "repositories": ["NEXUS_OAC01"], "mission_patterns": ["OAC-*"],
        "file_globs": ["server/jarvis_v1/minimum/generated/add1.py", "server/jarvis_v1/minimum/generated/sub1.py",
                       "server/jarvis_v1/minimum/generated/add1b.py"],
        "resources": {"max_ram_gb": 6, "max_missions": 3, "max_inferences_per_mission": 20},
        "duration_s": 3600, "premium_budget_eur": 0})
    t0 = time.time()
    results = loop.run(2, delegation_id=rec["delegation_id"])
    report = {"delegation_id": rec["delegation_id"], "results": results, "wall_s": round(time.time() - t0, 1),
              "premium_calls": 0, "native_review": loop.native_review_status(),
              "queue": [{"task_id": r["task_id"], "state": r["state"], "result": r.get("minimum_result")} for r in loop.queue().list_all()],
              "git": g("log", "--oneline").stdout}
    (out / "demo_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

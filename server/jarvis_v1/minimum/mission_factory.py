"""FCC01 Mission Factory for the autonomous loop.

The historical goal engine (jarvis_v1/goal_engine.py) plans IMPLEMENT/PROPOSE steps on TIER3_CLAUDE (premium) and the
mission planner (jarvis_v1/mission_planner.py) is read-only for Master V100: neither can feed a zero-premium local loop.
This factory generalises the deterministic builders used in MA03/ATC01 (ma03_missions, tr_bridge_build, tr006/tr008):
  spec -> validated mission (contract, tests, budget) + HIDDEN oracle computed by a reference implementation that must
  first pass the acceptance tests; contract examples must agree with the reference; oracle inputs must not appear in the
  tests. It borrows the goal engine's hard rules (premium_allowed False, bounded perimeter, explicit ids).
A built mission is only a PROPOSAL: submit() queues it as WAITING_APPROVAL; nothing runs before the owner approves.
Trading specs ('TR-'/'trading') are additionally checked by the trading action gate and carry the independent-
qualification requirement."""
import json
import os
import re
import subprocess
import sys
import tempfile

from . import common

ID_RE = re.compile(r"^(MA|TR|DT)-[0-9]{3}[A-Z]?$")
SAFE_IMPORTS = {"bisect", "datetime", "json", "math", "re", "collections", "itertools", "functools", "hashlib", "string"}
FORBIDDEN = ["I/O su file", "rete", "subprocess", "import fuori elenco", "accesso a dati di mercato o holdout",
             "modifica di file fuori da files_allowed", "esecuzione fuori dal confinamento AppContainer"]
BUDGET = {"implementation_attempts": 6, "review_rounds": 3, "test_timeout_s": 40, "inference_timeout_s": 300, "wall_budget_s": 2700}


class FactoryError(Exception):
    pass


def _dir():
    from . import loop
    return loop.CATALOG_DIR / "factory"


def validate(spec):
    if not isinstance(spec, dict):
        raise FactoryError("spec")
    for k in ("mission_id", "title", "goal", "module", "function", "signature", "rules", "tests", "reference", "cases"):
        if k not in spec:
            raise FactoryError("missing " + k)
    if not ID_RE.fullmatch(spec["mission_id"]):
        raise FactoryError("mission_id")
    if spec.get("premium_allowed", False) is not False:
        raise FactoryError("premium_allowed must be False")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,40}", spec["module"]) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,60}", spec["function"]):
        raise FactoryError("module/function name")
    if not set(spec.get("allowed_imports") or []) <= SAFE_IMPORTS:
        raise FactoryError("allowed_imports outside the safe set")
    if not isinstance(spec["rules"], list) or not spec["rules"]:
        raise FactoryError("rules")
    if not isinstance(spec["cases"], list) or len(spec["cases"]) < 3:
        raise FactoryError("at least 3 hidden oracle cases")
    if spec["mission_id"].startswith("TR-") or "trading" in (spec.get("tags") or []):
        from .capabilities import trading_action_check
        trading_action_check({"title": spec["title"], "goal": spec["goal"], "microtasks": [{"contract": {"rules": spec["rules"], "algorithm": spec.get("algorithm")},
                                                                                            "acceptance_tests": spec["tests"]}]})
    return spec


def build(spec):
    """Returns (mission, oracle, report). Raises FactoryError on any inconsistency."""
    validate(spec)
    d = tempfile.mkdtemp(prefix="factory_")
    with open(os.path.join(d, spec["module"] + ".py"), "w", encoding="utf-8") as f:
        f.write(spec["reference"])
    with open(os.path.join(d, "test_acc.py"), "w", encoding="utf-8") as f:
        f.write(spec["tests"])
    r = subprocess.run([sys.executable, "-s", "-m", "unittest", "test_acc"], cwd=d, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise FactoryError("reference fails the acceptance tests: " + r.stderr[-400:])
    ns = {}
    exec(compile(spec["reference"], "<reference>", "exec"), ns)        # noqa: S102 - owner-supplied reference, built offline
    fn = ns.get(spec["function"])
    if not callable(fn):
        raise FactoryError("reference does not define the function")
    for args, expect in (spec.get("examples_args") or []):
        if fn(*json.loads(json.dumps(args))) != expect:
            raise FactoryError("contract example disagrees with the reference: %r" % (args,))
    cases = []
    for args in spec["cases"]:
        s = json.dumps(args, ensure_ascii=False)
        for a in args:
            lit = json.dumps(a, ensure_ascii=False)
            if len(lit) >= 6 and (lit in spec["tests"] or repr(a) in spec["tests"]):
                raise FactoryError("oracle input visible in the acceptance tests: %s" % lit[:60])
        try:
            res = fn(*json.loads(s))
            cases.append({"args": args, "expect": list(res) if isinstance(res, tuple) else res})
        except Exception as e:  # noqa: BLE001
            cases.append({"args": args, "raises": type(e).__name__})
    mid = spec["mission_id"]
    trading = mid.startswith("TR-") or "trading" in (spec.get("tags") or [])
    mission = {"mission_id": mid, "title": spec["title"], "goal": spec["goal"], "tags": spec.get("tags") or [],
               "factory": {"built_at": common.now_iso(), "reference_sha256": common.sha256_text(spec["reference"]), "by": "mission_factory (FCC01)"},
               "integration_authorized": bool(spec.get("integration_authorized", False)) and not trading,
               "requires_independent_qualification": trading, "spec_revision": 1,
               "microtasks": [{"microtask_id": mid + "-T1", "objective": spec["goal"], "module": spec["module"], "function": spec["function"],
                               "baseline": spec.get("baseline", "successor candidate HEAD at assignment"),
                               "files_allowed": ["server/jarvis_v1/minimum/generated/%s.py" % spec["module"]],
                               "inputs_outputs": spec["signature"],
                               "contract": {"signature": spec["signature"], "rules": spec["rules"], "algorithm": spec.get("algorithm") or [],
                                            "examples": spec.get("examples") or {}},
                               "allowed_imports": sorted(spec.get("allowed_imports") or []), "acceptance_tests": spec["tests"],
                               "forbidden": FORBIDDEN, "budget": dict(BUDGET), "escalation": "Quarantena con miglior candidato conservato; nessun premium.",
                               "rollback": "Nessuna integrazione senza autorizzazione esplicita."}]}
    oracle = {"mission_id": mid, "module": spec["module"], "function": spec["function"], "cases": cases,
              "note": "Oracolo nascosto generato dalla Mission Factory (riferimento verificato sui test)."}
    report = {"mission_id": mid, "reference_passes_tests": True, "oracle_cases": len(cases), "raises": sum(1 for c in cases if "raises" in c), "trading": trading}
    return mission, oracle, report


def write(mission, oracle):
    from . import loop
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    common.atomic_write_json(d / (mission["mission_id"] + ".json"), mission)
    common.atomic_write_json(loop.CATALOG_DIR / "oracles" / (mission["mission_id"] + ".json"), oracle)
    return str(d / (mission["mission_id"] + ".json"))


def submit(mission, source="mission_factory"):
    """Queue as a PROPOSAL waiting for the owner's approval (Jarvis Mobile: approve/reject)."""
    from . import integrity, loop
    q = loop.queue()
    man = loop.manifest_for(mission, approval="EXPLICIT_USER_APPROVAL", created_by=source)
    q.submit(man, action="minimum_loop", action_params={"mission_id": mission["mission_id"],
                                                        "approved_digest": integrity.approval_digest(man, mission)})
    q.transition(man["task_id"], "QUEUED")
    q.transition(man["task_id"], "WAITING_APPROVAL", proposal_state="PROPOSED")
    return man["task_id"]

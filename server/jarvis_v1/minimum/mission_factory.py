"""FCC01 Mission Factory for the autonomous loop, extended by OAC-01.

The historical goal engine (jarvis_v1/goal_engine.py) plans IMPLEMENT/PROPOSE steps on TIER3_CLAUDE (premium) and the
mission planner (jarvis_v1/mission_planner.py) is read-only for Master V100: neither can feed a zero-premium local loop.
This factory generalises the deterministic builders used in MA03/ATC01 (ma03_missions, tr_bridge_build, tr006/tr008):
  spec -> validated mission (contract, tests, budget) + HIDDEN oracle.
Owner-offline build() keeps the historical reference-derived oracle for already trusted specs.
Untrusted inbox admission (build_untrusted) authenticates the spec first, never executes reference or tests on the host,
and accepts only an independently sourced oracle. A built mission is only a PROPOSAL until queued under a delegation
or approved by the owner. Trading specs stay training-only and require independent qualification."""
import json
import os
import re
import subprocess
import sys
import tempfile

from . import common

ID_RE = re.compile(r"^(MA|TR|DT|OAC)-[0-9]{3}[A-Z]?$")
CHILD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,40}$")
SAFE_IMPORTS = {"bisect", "datetime", "json", "math", "re", "collections", "itertools", "functools", "hashlib", "string"}
FORBIDDEN = ["I/O su file", "rete", "subprocess", "import fuori elenco", "accesso a dati di mercato o holdout",
             "modifica di file fuori da files_allowed", "esecuzione fuori dal confinamento AppContainer"]
BUDGET = {"implementation_attempts": 6, "review_rounds": 3, "test_timeout_s": 40, "inference_timeout_s": 300, "wall_budget_s": 2700}
MAX_CHILDREN = 8
FILE_RE = re.compile(r"^server/jarvis_v1/minimum/generated/[a-z_][a-z0-9_]{0,40}\.py$")


class FactoryError(Exception):
    pass


def _dir():
    from . import loop
    return loop.CATALOG_DIR / "factory"


def _child_specs(spec):
    if spec.get("children"):
        if not isinstance(spec["children"], list) or not spec["children"] or len(spec["children"]) > MAX_CHILDREN:
            raise FactoryError("children")
        return spec["children"]
    return [spec]


def _validate_child(child, mission_id):
    if not isinstance(child, dict):
        raise FactoryError("child")
    for k in ("module", "function", "signature", "rules", "tests"):
        if k not in child:
            raise FactoryError("missing " + k)
    cid = child.get("microtask_id") or (mission_id + "-T1")
    if not CHILD_RE.fullmatch(str(cid)):
        raise FactoryError("microtask_id")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,40}", child["module"]) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,60}", child["function"]):
        raise FactoryError("module/function name")
    if not set(child.get("allowed_imports") or []) <= SAFE_IMPORTS:
        raise FactoryError("allowed_imports outside the safe set")
    if not isinstance(child["rules"], list) or not child["rules"]:
        raise FactoryError("rules")
    deps = child.get("depends_on") or []
    if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
        raise FactoryError("depends_on")
    return cid


def validate_dag(children):
    ids = [c["microtask_id"] for c in children]
    if len(ids) != len(set(ids)):
        raise FactoryError("DUPLICATE_CHILD_ID")
    known = set(ids)
    graph = {c["microtask_id"]: list(c.get("depends_on") or []) for c in children}
    for cid, deps in graph.items():
        if cid in deps or any(d not in known for d in deps):
            raise FactoryError("DEPENDENCY_UNKNOWN")
    seen, stack = set(), set()

    def walk(n):
        if n in stack:
            raise FactoryError("DEPENDENCY_CYCLE")
        if n in seen:
            return
        stack.add(n)
        for d in graph[n]:
            walk(d)
        stack.remove(n)
        seen.add(n)

    for n in ids:
        walk(n)
    return True


def prevalidate_dag(spec):
    """Validate every child, path, import, dependency and static policy before any confinement or catalog write."""
    admitted = admit_spec(spec)
    from . import confine
    for child in admitted["children"]:
        if "reference" not in child or "tests" not in child:
            raise FactoryError("missing reference/tests")
        if child.get("oracle_cases") or child.get("oracle"):
            raise FactoryError("ORACLE_NOT_SEPARATED")
        ref_bad = confine.static_policy(child["reference"], child.get("allowed_imports") or [])
        test_bad = confine.static_policy(child["tests"], set(child.get("allowed_imports") or []) | {"unittest", child["module"]})
        if ref_bad:
            raise FactoryError("REFERENCE_STATIC_POLICY:" + ",".join(ref_bad[:4]))
        if test_bad:
            raise FactoryError("TEST_STATIC_POLICY:" + ",".join(test_bad[:4]))
        path = "server/jarvis_v1/minimum/generated/%s.py" % child["module"]
        if not FILE_RE.fullmatch(path):
            raise FactoryError("FILE_NOT_ALLOWED")
    return admitted


def admit_spec(spec):
    """Validate identity, DAG, paths, imports and digests. Does not execute reference or tests."""
    if not isinstance(spec, dict):
        raise FactoryError("spec")
    for k in ("mission_id", "title", "goal"):
        if k not in spec:
            raise FactoryError("missing " + k)
    if not ID_RE.fullmatch(spec["mission_id"]):
        raise FactoryError("mission_id")
    if spec.get("premium_allowed", False) is not False:
        raise FactoryError("premium_allowed must be False")
    children = []
    for raw in _child_specs(spec):
        cid = _validate_child(raw, spec["mission_id"])
        children.append(dict(raw, microtask_id=cid))
    validate_dag(children)
    if spec["mission_id"].startswith("TR-") or "trading" in (spec.get("tags") or []):
        from .capabilities import trading_action_check
        trading_action_check({"title": spec["title"], "goal": spec["goal"],
                              "microtasks": [{"contract": {"rules": children[0]["rules"], "algorithm": children[0].get("algorithm")},
                                              "acceptance_tests": children[0]["tests"]}]})
    return dict(spec, children=children)


def validate(spec):
    """Historical single-child validation used by owner-offline build()."""
    admitted = admit_spec(spec)
    if spec.get("children"):
        raise FactoryError("use admit_spec for multi-child missions")
    for k in ("module", "function", "signature", "rules", "tests", "reference", "cases"):
        if k not in spec:
            raise FactoryError("missing " + k)
    if not isinstance(spec["cases"], list) or len(spec["cases"]) < 3:
        raise FactoryError("at least 3 hidden oracle cases")
    return admitted


def _oracle_cases_visible(child, cases):
    tests = child["tests"]
    for case in cases:
        for a in case.get("args") or []:
            lit = json.dumps(a, ensure_ascii=False)
            if len(lit) >= 6 and (lit in tests or repr(a) in tests):
                raise FactoryError("oracle input visible in the acceptance tests: %s" % lit[:60])


def _oracle_inbox_path(oracle_id):
    from . import loop
    return loop.CATALOG_DIR / "oracle_inbox" / (oracle_id + ".json")


ORACLE_SEAL_FIELDS = ("mission_id", "oracle_id", "function", "module", "issuer", "issuer_session_id",
                      "tests_sha256", "contract_sha256", "cases")


def _oracle_mac(rec):
    from . import receipts
    import hmac
    import hashlib
    body = {k: rec.get(k) for k in ORACLE_SEAL_FIELDS}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(receipts._key(), raw, hashlib.sha256).hexdigest()


def _live_owner_session(session_token):
    from . import auth
    sess = auth.session_for(session_token) if session_token else None
    if not sess or not sess.get("id"):
        return None
    return sess


def oracle_issuer_admitted(rec):
    """Issuer authority is a live owner session already issued by minimum.auth, not a descriptive label."""
    from . import auth
    sid = (rec or {}).get("issuer_session_id")
    if not sid:
        return False
    return any(s.get("id") == sid for s in auth.list_sessions())


def seal_oracle(rec, session_token=None):
    """Seal an oracle with the existing receipt key after admitting the issuer's live owner session."""
    sess = _live_owner_session(session_token or rec.get("session_token"))
    if not sess:
        raise FactoryError("ORACLE_ISSUER_NOT_ADMITTED")
    sealed = dict(rec)
    sealed.pop("session_token", None)
    sealed["cases"] = list(rec.get("cases") or [])
    sealed["issuer"] = "owner-session:" + sess["id"]
    sealed["issuer_session_id"] = sess["id"]
    sealed["mac"] = _oracle_mac(sealed)
    return sealed


def load_separated_oracle(child, mission_id, oracle_id):
    """Oracle cases must come from oracle_inbox, issued separately from the untrusted spec."""
    path = _oracle_inbox_path(oracle_id)
    if not path.is_file() and oracle_id != mission_id:
        path = _oracle_inbox_path(mission_id)
    rec = common.read_json(path, None) if path.is_file() else None
    if not isinstance(rec, dict):
        raise FactoryError("ORACLE_NOT_INDEPENDENT")
    issuer = str(rec.get("issuer") or "")
    if not issuer or issuer in ("implementer", "agent-a", "agent-b", "agent-c", "factory_inbox"):
        raise FactoryError("ORACLE_ISSUER_NOT_INDEPENDENT")
    if not oracle_issuer_admitted(rec):
        raise FactoryError("ORACLE_ISSUER_NOT_ADMITTED")
    if rec.get("mission_id") != mission_id or rec.get("function") != child["function"]:
        raise FactoryError("ORACLE_CONTRACT_MISMATCH")
    if rec.get("module") not in (None, child.get("module")):
        raise FactoryError("ORACLE_CONTRACT_MISMATCH")
    if rec.get("mac") != _oracle_mac(dict(rec, oracle_id=rec.get("oracle_id") or oracle_id)):
        raise FactoryError("ORACLE_NOT_AUTHENTICATED")
    tests_sha = common.sha256_text(child["tests"])
    if rec.get("tests_sha256") != tests_sha:
        raise FactoryError("ORACLE_TESTS_MISMATCH")
    raw = rec.get("cases")
    if not isinstance(raw, list) or len(raw) < 3:
        raise FactoryError("ORACLE_NOT_INDEPENDENT")
    cases = []
    for item in raw:
        if not isinstance(item, dict) or "args" not in item or ("expect" not in item and "raises" not in item):
            raise FactoryError("ORACLE_CASE_SHAPE")
        cases.append({k: item[k] for k in ("args", "kwargs", "expect", "raises", "may_mutate") if k in item})
    _oracle_cases_visible(child, cases)
    contract_sha = rec.get("contract_sha256") or common.sha256_text(json.dumps({
        "mission_id": mission_id, "child": child.get("microtask_id") or (mission_id + "-T1"),
        "module": child["module"], "function": child["function"], "tests": child["tests"],
        "rules": child.get("rules") or [], "depends_on": child.get("depends_on") or []}, sort_keys=True))
    sealed = {
        "mission_id": mission_id, "oracle_id": oracle_id, "module": child["module"], "function": child["function"],
        "issuer": issuer, "issuer_session_id": rec.get("issuer_session_id"),
        "tests_sha256": rec.get("tests_sha256"), "contract_sha256": contract_sha, "cases": cases,
        "source": issuer, "oracle_sha256": common.sha256_text(json.dumps(cases, sort_keys=True)),
        "note": "Oracolo indipendente: file separato dall'inbox della specifica, issuer distinto.",
    }
    # Re-seal the catalog copy so consumption can revalidate the same binding after the inbox file is gone.
    sealed["mac"] = _oracle_mac(sealed)
    return sealed


def _microtask(spec, child, oracle_id):
    mid = spec["mission_id"]
    return {"microtask_id": child["microtask_id"], "objective": child.get("objective") or spec["goal"],
            "module": child["module"], "function": child["function"],
            "baseline": child.get("baseline", spec.get("baseline", "successor candidate HEAD at assignment")),
            "files_allowed": ["server/jarvis_v1/minimum/generated/%s.py" % child["module"]],
            "inputs_outputs": child["signature"],
            "contract": {"signature": child["signature"], "rules": child["rules"], "algorithm": child.get("algorithm") or [],
                         "examples": child.get("examples") or {}},
            "allowed_imports": sorted(child.get("allowed_imports") or []), "acceptance_tests": child["tests"],
            "forbidden": FORBIDDEN, "budget": dict(BUDGET), "escalation": "Quarantena con miglior candidato conservato; nessun premium.",
            "rollback": "Nessuna integrazione senza autorizzazione esplicita.",
            "depends_on": list(child.get("depends_on") or []), "oracle_id": oracle_id,
            "contract_sha256": common.sha256_text(json.dumps({"mission_id": mid, "child": child["microtask_id"],
                                                              "module": child["module"], "function": child["function"],
                                                              "tests": child["tests"], "rules": child["rules"],
                                                              "depends_on": child.get("depends_on") or []}, sort_keys=True))}


def _mission_from(spec, microtasks, reference_sha, mode):
    mid = spec["mission_id"]
    trading = mid.startswith("TR-") or "trading" in (spec.get("tags") or [])
    return {"mission_id": mid, "title": spec["title"], "goal": spec["goal"], "tags": spec.get("tags") or [],
            "factory": {"built_at": common.now_iso(), "reference_sha256": reference_sha, "by": "mission_factory (OAC-01)",
                        "admission": mode},
            "integration_authorized": bool(spec.get("integration_authorized", False)) and not trading,
            "requires_independent_qualification": trading, "spec_revision": int(spec.get("spec_revision") or 1),
            "baseline": spec.get("baseline"), "microtasks": microtasks}


def _confine_reference(child):
    from . import confine
    qual = confine.qualification()
    if not qual.get("all_six"):
        raise FactoryError("CONFINEMENT_NOT_QUALIFIED")
    static = confine.static_policy(child["reference"], child.get("allowed_imports") or [])
    if static:
        raise FactoryError("REFERENCE_STATIC_POLICY:" + ",".join(static[:4]))
    result = confine.run_tests(child["module"], child["reference"], child["tests"])
    if result.get("refused") == "CONFINEMENT_NOT_QUALIFIED" or not result.get("executed"):
        raise FactoryError(result.get("refused") or "CONFINEMENT_NOT_QUALIFIED")
    if not result.get("passed"):
        raise FactoryError("reference fails the acceptance tests")
    return result


def build(spec):
    """Owner-offline trusted build. Returns (mission, oracle, report). Raises FactoryError on any inconsistency."""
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
    child = dict(spec, microtask_id=mid + "-T1")
    mt = _microtask(spec, child, mid)
    mission = _mission_from(spec, [mt], common.sha256_text(spec["reference"]), "owner-offline")
    oracle = {"mission_id": mid, "module": spec["module"], "function": spec["function"], "cases": cases,
              "note": "Oracolo nascosto generato dalla Mission Factory (riferimento verificato sui test)."}
    report = {"mission_id": mid, "reference_passes_tests": True, "oracle_cases": len(cases),
              "raises": sum(1 for c in cases if "raises" in c), "trading": mid.startswith("TR-") or "trading" in (spec.get("tags") or [])}
    return mission, oracle, report


def build_untrusted(spec):
    """Inbox admission: spec validated before any execution; reference/tests only inside confinement; independent oracle."""
    admitted = prevalidate_dag(spec)
    children = admitted["children"]
    multi = bool(spec.get("children"))
    pending = []
    for child in children:
        oracle_id = child["microtask_id"] if multi else admitted["mission_id"]
        pending.append((child, oracle_id, load_separated_oracle(child, admitted["mission_id"], oracle_id)))
    microtasks, oracles, refs = [], [], []
    for child, oracle_id, oracle in pending:
        _confine_reference(child)
        microtasks.append(_microtask(admitted, child, oracle_id))
        oracles.append(oracle)
        refs.append(child["reference"])
    mission = _mission_from(admitted, microtasks, common.sha256_text("\n".join(refs)), "untrusted-confined")
    report = {"mission_id": mission["mission_id"], "reference_passes_tests": True,
              "oracle_cases": sum(len(o["cases"]) for o in oracles), "children": len(microtasks),
              "oracle_source": "independent", "host_exec": False}
    return mission, oracles, report


def mission_files(mission):
    files = []
    for mt in mission.get("microtasks") or []:
        files.extend(mt.get("files_allowed") or [])
    return files


def write(mission, oracle):
    from . import loop
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    common.atomic_write_json(d / (mission["mission_id"] + ".json"), mission)
    oracles = oracle if isinstance(oracle, list) else [oracle]
    for item in oracles:
        oid = item.get("oracle_id") or item.get("mission_id") or mission["mission_id"]
        common.atomic_write_json(loop.CATALOG_DIR / "oracles" / (oid + ".json"), item)
        if oid != mission["mission_id"] and item is oracles[0]:
            common.atomic_write_json(loop.CATALOG_DIR / "oracles" / (mission["mission_id"] + ".json"), item)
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

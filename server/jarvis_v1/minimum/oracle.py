"""Independent test oracle (MINIMUM-AUTONOMY-02). The vectors (inputs + expected results) never enter the container and
are never shown to a model. Inside a fresh qualified AppContainer a fixed probe imports the candidate function, evaluates
only the INPUTS and prints the observed results; the PARENT compares them with the expected values. Code that forges its
own 'tests passed' output cannot pass, because it does not know the expectations. Comparison is strict on type."""
import json
import math
from pathlib import Path

from . import common

ORACLE_DIR = common.PACKAGE_DIR / "missions" / "oracles"

PROBE = r'''import json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
def dec(v):
    if isinstance(v, dict) and set(v) == {"$float"}:
        return float(v["$float"])
    if isinstance(v, dict) and set(v) == {"$tuple"}:
        return tuple(dec(x) for x in v["$tuple"])
    if isinstance(v, dict):
        return {k: dec(x) for k, x in v.items()}
    if isinstance(v, list):
        return [dec(x) for x in v]
    return v
def enc(v):
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return {"t": type(v).__name__, "v": v}
    if isinstance(v, int):
        return {"t": "int", "v": str(v)}
    if isinstance(v, float):
        return {"t": "float", "v": repr(v)}
    if isinstance(v, (list, tuple)):
        return {"t": type(v).__name__, "v": [enc(x) for x in v]}
    if isinstance(v, dict):
        return {"t": "dict", "v": sorted([[enc(k), enc(x)] for k, x in v.items()], key=lambda kv: json.dumps(kv[0], sort_keys=True))}
    return {"t": "other", "v": type(v).__name__}
inputs = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "oracle_inputs.json"), encoding="utf-8"))
mod = __import__(inputs["module"])
fn = getattr(mod, inputs["function"])
out = []
for case in inputs["cases"]:
    args = dec(case.get("args", [])); kwargs = dec(case.get("kwargs", {}))
    snap = json.dumps(case.get("args", []))
    try:
        r = fn(*args, **kwargs)
        out.append({"ok": True, "r": enc(r), "mutated": json.dumps(enc(args), sort_keys=True) != json.dumps(enc(dec(json.loads(snap))), sort_keys=True)})
    except Exception as e:
        out.append({"ok": False, "exc": type(e).__name__})
print("ORACLE_OUTPUT " + json.dumps(out))
'''


def load(mission_id):
    p = ORACLE_DIR / (mission_id + ".json")
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _dec(v):
    if isinstance(v, dict) and set(v) == {"$float"}:
        return float(v["$float"])
    if isinstance(v, dict) and set(v) == {"$tuple"}:
        return tuple(_dec(x) for x in v["$tuple"])
    if isinstance(v, dict):
        return {k: _dec(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_dec(x) for x in v]
    return v


def _enc(v):
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return {"t": type(v).__name__, "v": v}
    if isinstance(v, int):
        return {"t": "int", "v": str(v)}
    if isinstance(v, float):
        return {"t": "float", "v": repr(v)}
    if isinstance(v, (list, tuple)):
        return {"t": type(v).__name__, "v": [_enc(x) for x in v]}
    if isinstance(v, dict):
        return {"t": "dict", "v": sorted([[_enc(k), _enc(x)] for k, x in v.items()], key=lambda kv: json.dumps(kv[0], sort_keys=True))}
    return {"t": "other", "v": type(v).__name__}


def compare(vectors, observed):
    """Pure comparison (testable without a container). Returns (passed, mismatches)."""
    cases = vectors["cases"]
    if not isinstance(observed, list) or len(observed) != len(cases):
        return False, [{"case": None, "why": "CASE_COUNT"}]
    bad = []
    for i, (c, o) in enumerate(zip(cases, observed)):
        if not isinstance(o, dict):
            bad.append({"case": i, "why": "SHAPE"})
            continue
        if "raises" in c:
            if o.get("ok") is not False or o.get("exc") != c["raises"]:
                bad.append({"case": i, "why": "EXPECTED_EXCEPTION", "expected": c["raises"], "got": o.get("exc") or "returned"})
            continue
        if o.get("ok") is not True:
            bad.append({"case": i, "why": "UNEXPECTED_EXCEPTION", "got": o.get("exc")})
            continue
        exp = _enc(_dec(c["expect"]))
        if o.get("r") != exp:
            bad.append({"case": i, "why": "VALUE", "expected": exp, "got": o.get("r")})
        if o.get("mutated") and not c.get("may_mutate"):
            bad.append({"case": i, "why": "INPUT_MUTATED"})
    return not bad, bad


def inputs_only(vectors):
    return {"module": vectors["module"], "function": vectors["function"],
            "cases": [{"args": c.get("args", []), "kwargs": c.get("kwargs", {})} for c in vectors["cases"]]}

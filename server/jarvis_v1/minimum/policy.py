"""Jarvis orchestration policy (MINIMUM AUTONOMY 03). Deterministic decisions used by loop.run_microtask; no new
orchestrator, no new storage engine: it reads the existing message log, Knowledge/Failure Memory and inference log.

Capabilities (MA03 §2):
  * complexity() + decompose(): automatic decomposition of a mission that is too complex for a small model into
    cumulative test stages (subsets of the UNMODIFIED acceptance tests); the last stage is always the full suite + oracle.
  * precheck(): deterministic capability preferred to inference/containers (parse, required function, top-level shape).
  * reuse_verified(): deterministic reuse of code already verified for the SAME spec/tests/oracle digests (zero inference).
  * rank_models() + choose_implementer(): model per activity from measured outcomes; agent/model switch on stagnation.
  * review_against_spec(): flags reviews that contradict a specification already satisfied by tests AND hidden oracle.
  * lessons_for(): automatic recovery of lessons and corrections (Failure Memory) specific to function and failure.
  * cache_get()/cache_put(): no repeated inference for an identical (agent, model, params, prompt).
"""
import ast
import json
import re

from . import common, knowledge

DEFAULT_LADDER = [("agent-a", "qwen2.5:3b-instruct"), ("agent-a", "gemma3:4b"), ("agent-b", "ministral-3:3b")]
COMPLEXITY_THRESHOLD = 22
STAGE_SIZE = 2
STAGNATION = 2          # consecutive failed attempts of one rung with no progress before switching


# ------------------------------------------------------------------ decomposition
def test_methods(tests_src):
    """Ordered (class, method) names of unittest test methods in the acceptance tests."""
    out = []
    for node in ast.parse(tests_src).body:
        if isinstance(node, ast.ClassDef):
            out += [(node.name, f.name) for f in node.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test")]
    return out


def complexity(mission, mt):
    c = mt.get("contract") or {}
    rules = c.get("rules") or []
    algo = c.get("algorithm") or []
    n_tests = len(test_methods(mt["acceptance_tests"]))
    prior_q = sum(1 for r in common.read_jsonl(common.state_dir() / "failure_memory.jsonl")
                  if r.get("mission_id") == mission["mission_id"] and " in quarantena" in (r.get("lesson") or ""))
    score = len(rules) + len(algo) + n_tests + len(mt.get("forbidden") or []) // 2 + 4 * prior_q
    return {"score": score, "rules": len(rules), "algorithm": len(algo), "tests": n_tests, "prior_quarantines": prior_q,
            "threshold": COMPLEXITY_THRESHOLD, "decompose": score >= COMPLEXITY_THRESHOLD or prior_q > 0}


def decompose(mt, size=STAGE_SIZE):
    """Cumulative stages over the acceptance-test methods, in file order. Stage k contains methods 0..(k+1)*size-1;
    the last stage is the full suite (None = run the original test source verbatim)."""
    names = test_methods(mt["acceptance_tests"])
    stages = []
    for end in range(size, len(names), size):
        stages.append([m for _, m in names[:end]])
    stages.append(None)
    return stages


def select_tests(tests_src, keep):
    """Acceptance tests restricted to the methods in `keep` (selection only: kept methods are byte-identical)."""
    if keep is None:
        return tests_src
    keep = set(keep)
    tree = ast.parse(tests_src)
    lines = tests_src.splitlines(keepends=True)
    drop = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for f in node.body:
                if isinstance(f, ast.FunctionDef) and f.name.startswith("test") and f.name not in keep:
                    start = (f.decorator_list[0].lineno if f.decorator_list else f.lineno) - 1
                    drop.append((start, f.end_lineno))
    for start, end in sorted(drop, reverse=True):
        del lines[start:end]
    return "".join(lines)


# ------------------------------------------------------------------ deterministic capabilities
def precheck(code, spec):
    """Cheap deterministic checks before any container run. Returns a list of problems (empty = ok)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return ["SYNTAX_ERROR riga %s: %s" % (e.lineno, e.msg)]
    names = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    probs = []
    if spec["function"] not in names:
        probs.append("FUNZIONE_MANCANTE: il modulo deve definire al livello superiore def %s(...)" % spec["function"])
    for n in tree.body:
        if isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Call):
            probs.append("CHIAMATA_AL_LIVELLO_MODULO riga %d: il modulo non deve eseguire codice all'import" % n.lineno)
    return probs


def _index_path():
    return common.state_dir() / "verified_index.jsonl"


def record_verified(digests, code, mission_id, outcome):
    common.append_jsonl(_index_path(), dict(digests, code=code, code_sha256=common.sha256_text(code), mission_id=mission_id,
                                            outcome=outcome, at=common.now_iso(), function=digests.get("function")))


def reuse_verified(digests):
    """Latest verified code for exactly the same spec/tests/oracle digests, or None.
    OAC-01: reuse requires a successful outcome and, when present, the same complete contract digest."""
    hit = None
    for r in common.read_jsonl(_index_path()):
        if r.get("outcome") not in ("INTEGRATE", "VERIFIED_TRAINING"):
            continue
        if all(r.get(k) == v for k, v in digests.items()) and common.sha256_text(r.get("code", "")) == r.get("code_sha256"):
            hit = r
    return hit


def donor_verified(function, contract_rules=()):
    """A previously verified solution for the same function, used only as a donor after a fresh verification."""
    hit = None
    rules = " ".join(str(r) for r in contract_rules).lower()
    for r in common.read_jsonl(_index_path()):
        if r.get("outcome") not in ("INTEGRATE", "VERIFIED_TRAINING"):
            continue
        if r.get("function") != function:
            continue
        if common.sha256_text(r.get("code", "")) != r.get("code_sha256"):
            continue
        if "bool" in rules and "bool" not in (r.get("code") or ""):
            continue
        hit = r
    return hit


def counterexample_blocks(review, recheck):
    """A reproducible counterexample blocks approval even when the original acceptance tests are green."""
    cex = (review or {}).get("counterexample")
    if not cex:
        return False
    return not (recheck or {}).get("passed")


# ------------------------------------------------------------------ model per activity + agent switch
def model_stats():
    """Measured outcomes per (agent, model) as implementer: attempts and attempts whose code passed tests+oracle."""
    stats = {}
    for line in common.read_jsonl(common.state_dir() / "attempt_outcomes.jsonl"):
        k = (line.get("agent"), line.get("model"))
        s = stats.setdefault(k, {"attempts": 0, "verified": 0})
        s["attempts"] += 1
        s["verified"] += 1 if line.get("verified") else 0
    return stats


def rank_models(ladder=DEFAULT_LADDER, stats=None, min_attempts=4):
    """Ladder ordered by Laplace-smoothed verified rate; rungs with too few measurements keep their default position."""
    stats = model_stats() if stats is None else stats

    def key(i_r):
        i, r = i_r
        s = stats.get(r) or {"attempts": 0, "verified": 0}
        rate = (s["verified"] + 1) / (s["attempts"] + 2) if s["attempts"] >= min_attempts else None
        return (-(rate if rate is not None else 0.5), i)
    return [r for _, r in sorted(enumerate(ladder), key=key)]


def choose_implementer(history, ladder):
    """Current rung: advance after STAGNATION consecutive failed attempts of the same rung that made no progress
    (same failure signature, same code, or inference error). Returns (agent, model, rung_index, reason)."""
    # MA3-F06: patches attempted while a rung is current count towards its stagnation (they share its failure)
    impls = [dict(h, implementer_attempt=True) for h in history if h.get("rung") is not None and "code_sha256" in h or h.get("implementer_attempt")]
    impls = [h for h in impls if h.get("rung") is not None]
    rung = 0
    streak, last_sig = 0, None
    for h in impls:
        if h["rung"] != rung:
            continue
        if h.get("verified_stage"):
            streak, last_sig = 0, None
            continue
        sig = h.get("failure_signature") or h.get("code_sha256")
        streak = streak + 1 if (last_sig is None or sig == last_sig or h.get("inference_error")) else 1
        last_sig = sig
        if streak >= STAGNATION and rung + 1 < len(ladder):
            rung, streak, last_sig = rung + 1, 0, None
    agent, model = ladder[rung]
    reason = "rung %d/%d (%s %s)" % (rung + 1, len(ladder), agent, model) + (" dopo stallo del rung precedente" if rung else "")
    return agent, model, rung, reason


def record_attempt(agent, model, mission_id, verified):
    common.append_jsonl(common.state_dir() / "attempt_outcomes.jsonl", {"at": common.now_iso(), "agent": agent, "model": model,
                                                                         "mission_id": mission_id, "verified": bool(verified)})


# ------------------------------------------------------------------ reviews incompatible with the specification
def review_against_spec(review, tests_passed, oracle_passed):
    """A REQUEST_CHANGES on code that already passes the acceptance tests and the hidden oracle contradicts the
    specification as encoded by both; it is never silently accepted nor silently ignored (adjudication decides)."""
    if not review:
        return {"incompatible": False}
    if review.get("counterexample"):
        # A new reproducible counterexample is evidence, not a contradiction of the encoded specification.
        return {"incompatible": False, "counterexample": True}
    if review.get("verdict") == "APPROVE" and (review.get("issues") or []) and tests_passed and oracle_passed:
        return {"incompatible": True, "why": "APPROVE con obiezioni su codice che soddisfa test e oracolo",
                "issues": len(review.get("issues") or [])}
    if review.get("verdict") == "APPROVE":
        return {"incompatible": False}
    if tests_passed and oracle_passed:
        return {"incompatible": True, "why": "richiesta di modifiche su codice che soddisfa test di accettazione e oracolo nascosto",
                "issues": len(review.get("issues") or [])}
    return {"incompatible": False}


# ------------------------------------------------------------------ lessons
_IMPORT = re.compile(r"^IMPORT(?:_FROM)?:([\w.]+)")


def lesson_from_violation(function, violations, allowed):
    names = sorted({m.group(1) for v in violations for m in [_IMPORT.search(str(v))] if m})
    if names:
        return "%s: import non ammesso %s; ammessi solo %s." % (function, ", ".join(names), ", ".join(allowed) or "nessuno")
    return "%s: violazione della politica statica: %s." % (function, "; ".join(str(v) for v in violations)[:200])


def lessons_for(mission, mt, failure_signature=None, limit=5):
    """Function-specific lessons first (same function, same failure), then the general retrieval."""
    fn = mt["function"]
    own = []
    for r in common.read_jsonl(common.state_dir() / "failure_memory.jsonl"):
        txt = r.get("lesson") or ""
        if txt.startswith(fn + ":") or (failure_signature and r.get("signature") == failure_signature):
            if txt not in own:
                own.append(txt)
    general = [x["text"] for x in knowledge.retrieve(mission["goal"] + " " + fn, mission.get("tags", []), limit=limit)]
    out = own[-3:] + [g for g in general if g not in own]
    return out[:limit]


# ------------------------------------------------------------------ inference cache
def cache_key(agent, model, prompt, **params):
    return common.sha256_text(json.dumps([agent, model, sorted(params.items()), prompt], ensure_ascii=False, sort_keys=True, default=str))


def cache_get(key):
    hit = None
    for r in common.read_jsonl(common.state_dir() / "inference_cache.jsonl"):
        if r.get("key") == key:
            hit = r
    return hit


def cache_put(key, agent, model, res):
    if res.get("success"):
        common.append_jsonl(common.state_dir() / "inference_cache.jsonl", {"key": key, "agent": agent, "model": model, "at": common.now_iso(),
                                                                            "response_text": res.get("response_text"),
                                                                            "prompt_sha256": res.get("prompt_sha256")})

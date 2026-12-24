"""Minimum Autonomous Development Loop (MINIMUM-AUTONOMY-01).

goal -> knowledge -> microtasks -> executable spec -> capability selection -> assignment -> isolated execution ->
deterministic tests -> error-guided correction -> evidence -> review by a DIFFERENT agent -> integration into the
authorized candidate branch or quarantine -> Knowledge/Failure Memory -> next eligible mission.

Missions live in the existing orchestrator_v1 TaskQueue. Every step is checkpointed (atomic JSON) so an interrupted
run resumes without repeating effects. Only localhost services are contacted (Ollama); premium calls: none by design.
"""
import hashlib
import pathlib
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from orchestrator_v1.core.task_queue import TaskQueue

from . import capabilities, candidates, delegation, policy, agents, common, confine, integrity, knowledge, messages, oracle, receipts

LOOP_VERSION = "minimum-loop 6.4.0 (oac-pr05)"
CATALOG_DIR = common.PACKAGE_DIR / "missions"
REPO_ROOT = pathlib.Path(os.environ.get("NEXUS_MIN_REPO") or str(common.CANDIDATE_ROOT))
GENERATED_DIR = REPO_ROOT / "server" / "jarvis_v1" / "minimum" / "generated"
POLICY_BUDGET = {"implementation_attempts": 6, "review_rounds": 3, "test_timeout_s": 40, "inference_timeout_s": 300, "wall_budget_s": 2700}
_CTX = {"task_id": None, "token": None, "last_task_id": None}
CRASH_AFTER = os.environ.get("NEXUS_MIN_CRASH_AFTER", "")


def queue():
    return TaskQueue(str(common.state_dir() / "task_queue.json"))


def task_id_for(mission_id):
    return "TASK_" + mission_id.replace("-", "_")


def manifest_for(m, approval="AUTO", created_by="owner-directive:MINIMUM-AUTONOMY-01"):
    kids = m.get("microtasks") or []
    t = kids[0] if kids else {}
    files = []
    for mt in kids:
        files.extend(mt.get("files_allowed") or [])
    return {"task_id": task_id_for(m["mission_id"]), "title": m["title"][:200], "objective": m["goal"][:2000],
            "task_type": "CODE" if t else "RESEARCH", "priority": "NORMAL", "risk_level": "A1",
            "scientific_risk": "NONE", "code_risk": "LOW" if t else "NONE", "financial_risk": "NONE",
            "required_capabilities": ["local_code_generation", "local_review", "confined_tests"] if t else ["local_planning"],
            "deterministic_tools_available": True, "repo_scope": "NEXUS_MINIMUM_AUTONOMY_01/candidate",
            "files_allowed": files, "files_forbidden": ["**/.env", "MQL5/**", "server/trading_v1/**"],
            "dependencies": [], "blockers": [], "expected_artifacts": files or ["plan proposal"],
            "success_criteria": ["acceptance tests pass in AppContainer", "independent local review APPROVE"] if t else ["plan proposal recorded"],
            "verifier": "jarvis_v1.minimum.confine.run_tests", "estimated_complexity": "SMALL", "estimated_runtime": "15m",
            "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP", "fallback_executors": ["TIER2_LOCAL_STRONG"],
            "approval_required": approval, "created_by": created_by, "created_at": common.now_iso(),
            "tenant_id": "max", "account_scope_id": None}


def load_catalog():
    """MA missions (integration into the candidate authorized) + the eight LDC missions, preserved byte-for-byte in
    missions/ldc/ and run as TRAINING (their rollback says 'No integration authorized'). The policy budget is applied by
    the loader and recorded, never written back into the LDC files."""
    out = {}
    for f in sorted(glob.glob(str(CATALOG_DIR / "MA-*.json"))):
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
        m.setdefault("integration_authorized", True)
        out[m["mission_id"]] = m
    # MA03: Trading missions (TR-*) enter the catalog ONLY when progressively admitted (tr_admission.json); always training.
    admitted = (common.read_json(common.state_dir() / "tr_admission.json", {}).get("admitted") or {})
    for f in sorted(glob.glob(str(CATALOG_DIR / "tr" / "TR-*.json"))):
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
        if m.get("mission_id") not in admitted:
            continue
        m["integration_authorized"] = False
        for mt in m["microtasks"]:
            mt["budget"] = dict(POLICY_BUDGET)
        out[m["mission_id"]] = m
    # FCC01: missions built by the Mission Factory (proposals until the owner approves them in the queue)
    for f in sorted(glob.glob(str(CATALOG_DIR / "factory" / "*-*.json")) + glob.glob(str(CATALOG_DIR / "factory" / "OAC-*.json"))):
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
        m["integration_authorized"] = bool(m.get("integration_authorized", False))
        for mt in m.get("microtasks") or []:
            mt["budget"] = dict(POLICY_BUDGET)
        out[m["mission_id"]] = m
    for f in sorted(glob.glob(str(CATALOG_DIR / "ldc" / "LDC-*.json"))):
        with open(f, encoding="utf-8-sig") as fh:
            m = json.load(fh)
        m["integration_authorized"] = False
        m["source_sha256"] = hashlib.sha256(open(f, "rb").read()).hexdigest()
        for mt in m["microtasks"]:
            mt["original_budget"] = mt["budget"]
            mt["budget"] = dict(POLICY_BUDGET)
        out[m["mission_id"]] = m
    return out


def _exists(q, tid):
    try:
        return q.get(tid) is not None
    except KeyError:
        return False


def seed(approved_by="owner-directive:MINIMUM-AUTONOMY-01"):
    q = queue()
    added = []
    for mid, m in load_catalog().items():
        tid = task_id_for(mid)
        if _exists(q, tid):
            continue
        man = manifest_for(m)
        q.submit(man, action="minimum_loop", action_params={"mission_id": mid, "approved_by": approved_by,
                                                            "approved_digest": integrity.approval_digest(man, m)})
        q.transition(tid, "QUEUED")
        added.append(tid)
    return added


def submit_goal(text, source="jarvis-mobile"):
    """Owner goal from the phone: recorded as a PROPOSAL waiting for explicit approval. Nothing runs before approval."""
    q = queue()
    mid = "GOAL-%s" % time.strftime("%Y%m%d%H%M%S")
    m = {"mission_id": mid, "title": text[:80], "goal": text[:2000], "microtasks": []}
    man = manifest_for(m, approval="EXPLICIT_USER_APPROVAL", created_by=source)
    q.submit(man, action="goal_intake", action_params={"mission_id": mid, "text": text[:2000]})
    q.transition(man["task_id"], "QUEUED")
    q.transition(man["task_id"], "WAITING_APPROVAL", proposal_state="PROPOSED")
    return man["task_id"]


def decide(task_id, approve, who="owner"):
    q = queue()
    rec = q.get(task_id)
    if rec["state"] != "WAITING_APPROVAL":
        raise ValueError("NOT_WAITING_APPROVAL")
    if approve:
        return q.transition(task_id, "QUEUED", approved_by=who, approved_at=common.now_iso(), proposal_state="APPROVED")
    return q.transition(task_id, "CANCELLED", rejected_by=who, proposal_state="REJECTED")


# ------------------------------------------------------------------ checkpointed execution
class Checkpoint:
    def __init__(self, task_id):
        self.path = common.state_dir() / "missions" / task_id / "checkpoint.json"
        self.data = common.read_json(self.path, {"task_id": task_id, "steps": {}, "state": {}, "resumes": 0})

    def done(self, name):
        return self.data["steps"].get(name, {}).get("status") == "DONE"

    def get(self, name):
        return self.data["steps"].get(name, {}).get("result")

    def mark(self, name, result, ms=None):
        self.data["steps"][name] = {"status": "DONE", "result": result, "at": common.now_iso(), "ms": ms}
        common.atomic_write_json(self.path, self.data)
        if CRASH_AFTER and CRASH_AFTER == name:
            common.append_jsonl(common.state_dir() / "loop_events.jsonl", {"at": common.now_iso(), "event": "SIMULATED_CRASH", "after": name})
            os._exit(17)

    def save(self):
        common.atomic_write_json(self.path, self.data)


def _delegation_guard():
    """DA01: a delegated mission re-checks its delegation (signature, expiry, revocation, STOP) at every step/attempt."""
    did = _CTX.get("delegation_id")
    if did:
        try:
            delegation.load(did)
        except delegation.DelegationError as e:
            raise common.Stopped("DELEGATION:" + e.reason)


def _renew():
    _delegation_guard()
    if common.stop_requested():
        raise common.Stopped("effect")
    if _CTX["task_id"] and _CTX["token"]:
        integrity.renew(queue(), _CTX["task_id"], _CTX["token"])


def _effect_guard():
    """STOP, delegation, lease and claim are rechecked at the side-effect boundary, not only before a long step."""
    if common.stop_requested():
        raise common.Stopped("effect")
    _renew()
    if _CTX.get("task_id") and _CTX.get("token"):
        queue().assert_claim(_CTX["task_id"], _CTX["token"])


def step(cp, name, fn):
    if cp.done(name):
        return cp.get(name)
    if common.stop_requested():
        raise common.Stopped(name)
    _renew()                                       # fencing: a lost claim stops the step here
    t0 = time.monotonic()
    result = fn()
    cp.mark(name, result, common.monotonic_ms(t0))
    return result


def _event(**kw):
    kw["at"] = common.now_iso()
    common.append_jsonl(common.state_dir() / "loop_events.jsonl", kw)


def _git(*args, timeout=120):
    r = subprocess.run(["git", "-C", str(REPO_ROOT), "-c", "user.name=NEXUS Jarvis Loop",
                        "-c", "user.email=jarvis-loop@nexus.local"] + list(args), capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


RESOURCE_WAIT_S = int(os.environ.get("NEXUS_MIN_RESOURCE_WAIT_S", "30"))
RESOURCE_WAIT_MAX = int(os.environ.get("NEXUS_MIN_RESOURCE_WAIT_MAX", "20"))


def _resource_wait(st, res, mid, cp):
    """A Resource Governor denial is NOT an attempt: wait (bounded) and retry the same step. Returns True if waited."""
    err = str(res.get("error") or "")
    if res.get("success") or not err.startswith(("RESOURCE_", "LEASE_")):
        return False
    st["resource_waits"] = st.get("resource_waits", 0) + 1
    _event(event="RESOURCE_WAIT", mission=mid, reason=err, n=st["resource_waits"])
    if st["resource_waits"] > RESOURCE_WAIT_MAX:
        st["resource_final"] = {"outcome": "QUARANTINE", "reason": "RESOURCE_UNAVAILABLE:" + err[:80]}
    cp.save()
    if not st.get("resource_final"):
        time.sleep(RESOURCE_WAIT_S)
    return True


def _oracle_for(mission, mt):
    return oracle.load((mt or {}).get("oracle_id") or mission["mission_id"])


def _cand_key(mission, mt):
    return candidates.contract_key(mission["mission_id"], (mt or {}).get("microtask_id"), (mt or {}).get("contract_sha256"))


def _digests(mission, mt):
    vec = _oracle_for(mission, mt)
    d = {"spec_sha256": _spec_sha(mt), "tests_sha256": common.sha256_text(mt["acceptance_tests"]),
         "oracle_sha256": receipts.digest(vec) if vec else "0" * 64, "function": mt.get("function")}
    if mt.get("contract_sha256"):
        d["contract_sha256"] = mt["contract_sha256"]
    return d


def _preserve(st, mission, mt, impl_msg_id):
    """ATC01 §2: preserve the best verified candidate (tests + oracle passed) with hashes, attempt, results. Not approval."""
    m = messages.get(impl_msg_id) or {}
    lt, lo = st.get("last_test") or {}, st.get("last_oracle") or {}
    d = _digests(mission, mt)
    rec, changed = candidates.preserve("minimum-loop", _cand_key(mission, mt), dict(
        d, code=st["code"], attempt=st.get("attempt"), author=m.get("from"), impl_msg_id=impl_msg_id,
        tests_passed=lt.get("passed") is True, oracle_passed=lo.get("passed") is True, oracle_mismatches=lo.get("mismatches") or 0,
        tests_failures=((lt.get("summary") or {}).get("failures") or 0), test_result_sha256=receipts.digest(lt.get("summary")),
        oracle_result_sha256=receipts.digest({k: lo.get(k) for k in ("passed", "cases", "mismatches", "code_sha256", "vectors_sha256")})))
    if rec and rec.get("spec_sha256") == d["spec_sha256"]:
        st["best_candidate"] = rec["code_sha256"]
    if changed:
        _event(event="BEST_CANDIDATE_PRESERVED", task=_CTX.get("task_id"), code_sha256=rec["code_sha256"], attempt=rec.get("attempt"))


def _from_best(st, mid, previous, failure):
    """A later version regressed below the preserved verified candidate: the next attempt restarts from the preserved code."""
    b = candidates.best("minimum-loop", st.get("cand_key") or mid)
    if not b or b.get("code_sha256") != st.get("best_candidate"):
        return previous
    st["best_restored"] = st.get("best_restored", 0) + 1
    _event(event="BEST_CANDIDATE_RESTORED", task=_CTX.get("task_id"), code_sha256=b["code_sha256"], n=st["best_restored"])
    return {"code": b["code"], "test_output": ("La tua ultima modifica ha introdotto una regressione (%s). La versione qui sotto (code_id %s) "
                                               "supera test di accettazione e oracolo nascosto: riparti da questa e cambia solo cio' che la "
                                               "specifica richiede davvero." % (str(failure)[:600], b["code_sha256"][:8])),
            "best_candidate": b["code_sha256"]}


ROLE_OF = {"agent-a": "implementer", "agent-b": "reviewer", "agent-c": "arbiter", "jarvis": "coordinator", "verifier": "coordinator", "oracle": "coordinator"}


def _form_team(q, task_id, token):
    """DA01 Workforce: dynamic team under the delegation; direct messages through the ORIGINAL TeamExchange + EventLedger."""
    from jarvis_v1.team_collaboration import TeamExchange
    from orchestrator_v1.core.ledger import EventLedger
    from .delegated_team import DelegatedTeam
    team = DelegatedTeam(_CTX["delegation_id"], q, task_id, token)
    _CTX["team"] = team
    _CTX["exchange"] = TeamExchange(team, EventLedger(str(common.state_dir() / "team_ledger_v1.jsonl")), max_messages=32)
    _CTX["team_budget_noted"] = False


def _post(mission_id, sender, recipient, kind, content, **kw):
    """messages.post + the same message, as digests, between team members through TeamExchange (when a team exists)."""
    m = getattr(messages, "post")(mission_id, sender, recipient, kind, content, **kw)
    ex, team = _CTX.get("exchange"), _CTX.get("team")
    if ex and team:
        a, b = ROLE_OF.get(sender), ROLE_OF.get(recipient)
        if a and b and a != b and a in team.grants and b in team.grants:
            try:
                ex.send(team.grants[a].secret, b, m["msg_id"], {"kind": kind, "content_sha256": m["content_sha256"], "in_reply_to": m["in_reply_to"]})
            except delegation.DelegationError as e:
                raise common.Stopped("DELEGATION:" + e.reason)
            except ValueError as e:
                if "budget" in str(e) and not _CTX.get("team_budget_noted"):
                    _CTX["team_budget_noted"] = True
                    _event(event="TEAM_MESSAGE_BUDGET_REACHED", task=_CTX.get("task_id"))
    return m


def _outcome(st, mid, verified):
    """Measured outcome per implementer (agent, model) for rank_models; patches and reuse are attributed to their author."""
    m = messages.get(st.get("impl_msg_id")) or {}
    model = (m.get("meta") or {}).get("model")
    if m.get("from") in ("agent-a", "agent-b", "agent-c") and model and st.get("outcome_for") != m.get("msg_id"):
        st["outcome_for"] = m.get("msg_id")
        policy.record_attempt(m["from"], model, mid, verified)


def run_microtask(cp, mission, mt):
    mid = mission["mission_id"]
    st = cp.data["state"]
    st["cand_key"] = _cand_key(mission, mt)
    prefix = "" if len(mission.get("microtasks") or []) <= 1 else (mt["microtask_id"] + ":")

    def S(name):
        return prefix + name

    lessons = step(cp, S("02_knowledge"), lambda: policy.lessons_for(mission, mt))
    spec = step(cp, S("04_spec"), lambda: {k: mt[k] for k in ("microtask_id", "objective", "module", "function", "baseline", "files_allowed",
                                                            "inputs_outputs", "contract", "allowed_imports", "forbidden", "budget", "escalation", "rollback")}
                | {"acceptance_tests_sha256": common.sha256_text(mt["acceptance_tests"])})

    def select():
        # MA03: deterministic capabilities first (verified reuse), then the measured model ladder; decomposition by complexity.
        rev = agents.IDENTITIES["agent-b"]
        cx = policy.complexity(mission, mt)
        hit = policy.reuse_verified(_digests(mission, mt))
        donor = None if hit else policy.donor_verified(mt.get("function"), (mt.get("contract") or {}).get("rules") or [])
        if donor:
            hit = donor
        ladder = [list(r) for r in policy.rank_models()]
        return {"deterministic_generator": "verified_reuse" if hit else None,
                "reuse": {"code_sha256": hit["code_sha256"], "from_mission": hit["mission_id"], "at": hit["at"],
                          "donor": bool(donor)} if hit else None,
                "reason": "codice gia' verificato per gli stessi digest di specifica/test/oracolo" if hit else
                          "nessuna capacita' deterministica per questa funzione: serve un modello locale",
                "ladder": ladder, "complexity": cx, "stages": policy.decompose(mt) if cx["decompose"] else [None],
                "reviewer": {"agent": "agent-b", "model": rev["model"], "cache": True}, "verifier": "policy.precheck + confine.run_tests (AppContainer) + oracolo",
                "premium": "non ammesso (premium_allowed=false)"}
    sel = step(cp, S("05_select"), select)
    stages = sel["stages"]
    st.setdefault("stage", 0)
    step(cp, S("06_assign"), lambda: _post(mid, "jarvis", "agent-a", "ASSIGN",
                                                json.dumps({"spec": spec, "lessons": lessons}, ensure_ascii=False))["msg_id"])

    budget = mt["budget"]
    st.setdefault("attempt", 0)
    st.setdefault("review_round", 0)
    st.setdefault("history", [])
    cp.save()
    deadline = time.time() + budget["wall_budget_s"] * (1 + 0.5 * (len(stages) - 1))
    max_attempts = budget["implementation_attempts"] + (len(stages) - 1)

    def stage_tests():
        return policy.select_tests(mt["acceptance_tests"], stages[min(st["stage"], len(stages) - 1)])

    def final_stage():
        return st["stage"] >= len(stages) - 1
    previous = st.get("previous")
    impl_msg_id = st.get("impl_msg_id")
    final = None
    while True:
        if common.stop_requested():
            raise common.Stopped("before_attempt")
        _renew()                                   # lease heartbeat: a mission can last longer than one 900 s lease
        if time.time() > deadline:
            final = {"outcome": "QUARANTINE", "reason": "WALL_BUDGET_EXCEEDED"}
            break
        # ---- 7. implementation (Agent A) unless the last attempt's result is already persisted
        if st.get("phase") in (None, "IMPLEMENT"):
            if st["attempt"] >= max_attempts:
                final = {"outcome": "QUARANTINE", "reason": "ATTEMPTS_EXHAUSTED"}
                break
            if sel.get("reuse") and not st.get("reuse_tried"):
                # deterministic capability: zero inference, same verification and review as any other code
                st["reuse_tried"] = True
                hit = policy.reuse_verified(_digests(mission, mt)) or policy.donor_verified(mt.get("function"), (mt.get("contract") or {}).get("rules") or [])
                if hit and hit["code_sha256"] == sel["reuse"]["code_sha256"]:
                    st["attempt"] += 1
                    m = _post(mid, "jarvis", "jarvis", "IMPLEMENTATION", hit["code"], meta={"deterministic": "verified_reuse", "attempt": st["attempt"],
                                                                                                      "reuse_of_mission": hit["mission_id"]})
                    impl_msg_id = st["impl_msg_id"] = m["msg_id"]
                    st["code"] = hit["code"]
                    st["impl_agent"], st["impl_model"], st["rung"] = "jarvis", None, None
                    st["stage"] = len(stages) - 1
                    st["phase"] = "TEST"
                    cp.save()
                    continue
            agent, model, rung, why = policy.choose_implementer(st["history"], [tuple(r) for r in sel["ladder"]])
            prompt = agents.implementer_prompt(spec, lessons, previous, tests=stage_tests())
            psha = agents.prompt_sha(agent, prompt)
            repeat = bool(previous) and len([h for h in st["history"] if h.get("code_sha256") == common.sha256_text(previous.get("code", ""))]) >= 1
            if psha in st.setdefault("sent_prompts", {}).get(model, []) and not repeat:
                # identical prompt already answered by this model in this mission: no repeated inference, count as stagnation
                st["history"].append({"implementer_attempt": True, "rung": rung, "failure_signature": "REPEATED_PROMPT", "model": model,
                                      "skipped_inference": True})
                _event(event="REPEATED_PROMPT_SKIPPED", task=_CTX.get("task_id"), model=model)
                if policy.choose_implementer(st["history"], [tuple(r) for r in sel["ladder"]])[2] == rung:
                    repeat = True          # nowhere to switch: diversify instead of re-asking the same thing
                else:
                    cp.save()
                    continue
            res = agents.infer(agent, prompt, model=model, timeout=budget["inference_timeout_s"], temperature=0.7 if repeat else 0.2)
            if _resource_wait(st, res, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            st["attempt"] += 1
            st["sent_prompts"].setdefault(model, []).append(psha)
            st["impl_agent"], st["impl_model"], st["rung"] = agent, model, rung
            if not res.get("success"):
                st["history"].append({"attempt": st["attempt"], "model": model, "inference_error": res.get("error"), "implementer_attempt": True, "rung": rung})
                knowledge.add_failure(mid, "INFERENCE:" + str(res.get("error"))[:80], "Inferenza fallita con %s: %s" % (model, res.get("error")), ["inference", model])
                cp.save()
                continue
            code = agents.extract_code(res["response_text"])
            code_sha = common.sha256_text(code)
            if any(h.get("code_sha256") == code_sha and h.get("stage") == st.get("stage") for h in st["history"]):
                st["history"].append({"attempt": st["attempt"], "author": agent, "code_sha256": code_sha,
                                      "failure_signature": "IDENTICAL_ATTEMPT", "implementer_attempt": True,
                                      "rung": rung, "stage": st.get("stage"), "skipped_reverify": True})
                knowledge.add_failure(mid, "IDENTICAL_ATTEMPT", "%s: stesso codice gia' verificato in questa missione; cambiare strategia." % spec["function"],
                                      mission.get("tags", []))
                _event(event="IDENTICAL_ATTEMPT", task=_CTX.get("task_id"), code_sha256=code_sha)
                st["phase"] = "IMPLEMENT"
                cp.save()
                continue
            parent = [st["last_review_msg_id"]] if st.get("last_review_msg_id") else []
            m = _post(mid, agent, "jarvis", "IMPLEMENTATION", code, in_reply_to=parent + ([impl_msg_id] if impl_msg_id else []),
                              meta={"model": model, "attempt": st["attempt"], "prompt_sha256": res["prompt_sha256"], "rung": rung, "why": why, "stage": st["stage"],
                                    "wall_s": res.get("wall_seconds"), "eval_count": res.get("eval_count")})
            impl_msg_id = st["impl_msg_id"] = m["msg_id"]
            st["code"] = code
            st["phase"] = "TEST"
            cp.save()
        # ---- 8. deterministic verification: static policy + confined tests
        if st["phase"] == "TEST":
            code = st["code"]
            pre = policy.precheck(code, spec)
            violations = pre or confine.static_policy(code, spec["allowed_imports"])
            if violations:
                tr = {"executed": False, "passed": False, "refused": "PRECHECK" if pre else "STATIC_POLICY", "violations": violations}
                knowledge.add_failure(mid, "STATIC:" + str(violations[0])[:80], policy.lesson_from_violation(spec["function"], violations, spec["allowed_imports"]),
                                      mission.get("tags", []))
            else:
                tr = confine.run_tests(spec["module"], code, stage_tests(), timeout_s=budget["test_timeout_s"])
            tr["code_sha256"] = common.sha256_text(code)
            tr["stage"] = st["stage"]
            test_text = json.dumps({k: tr.get(k) for k in ("passed", "refused", "violations", "summary", "exit_code", "timed_out")}, ensure_ascii=False)
            tm = _post(mid, "verifier", "jarvis", "TEST_RESULT", test_text, in_reply_to=[impl_msg_id],
                               meta={"code_sha256": common.sha256_text(code), "seconds": tr.get("seconds")})
            st["history"].append({"attempt": st["attempt"], "author": (messages.get(impl_msg_id) or {}).get("from"), "code_sha256": common.sha256_text(code), "tests_passed": tr.get("passed"),
                                  "refused": tr.get("refused"), "violations": tr.get("violations"), "summary": tr.get("summary"),
                                  "test_msg_id": tm["msg_id"], "stage": st["stage"],
                                  "implementer_attempt": ((messages.get(impl_msg_id) or {}).get("meta") or {}).get("rung") is not None,
                                  "rung": st.get("rung")})
            st["last_test"] = tr
            if tr.get("passed") and not final_stage():
                # decomposition: this cumulative stage is satisfied; extend to the next stage (not a failure, not a review)
                k = st["stage"]
                st["history"][-1]["verified_stage"] = k + 1
                st["stage"] += 1
                previous = st["previous"] = {"code": code, "test_output": "Fase %d di %d superata. Mantieni il comportamento attuale e ora estendi la "
                                             "funzione perche' superi anche i nuovi test qui sotto (stessa specifica)." % (k + 1, len(stages))}
                _event(event="STAGE_PASSED", task=_CTX.get("task_id"), stage=k + 1, of=len(stages))
                st["phase"] = "IMPLEMENT"
                cp.save()
                continue
            if tr.get("passed"):
                vec = _oracle_for(mission, mt)
                orc = confine.run_oracle(spec["module"], code, vec, timeout_s=budget["test_timeout_s"]) if vec else \
                    {"executed": False, "passed": False, "refused": "NO_ORACLE"}
                orc["code_sha256"] = orc.get("code_sha256") or common.sha256_text(code)
                st["last_oracle"] = orc
                om = _post(mid, "oracle", "jarvis", "ORACLE_RESULT",
                                   json.dumps({k: orc.get(k) for k in ("passed", "cases", "mismatches", "refused")}), in_reply_to=[impl_msg_id],
                                   meta={"code_sha256": common.sha256_text(code), "vectors_sha256": orc.get("vectors_sha256")})
                st["history"][-1].update({"oracle_passed": orc.get("passed"), "oracle_mismatches": orc.get("mismatches"), "oracle_msg_id": om["msg_id"]})
                if not orc.get("passed"):
                    # the hidden expectations are NOT revealed to the agents: only the count of failed hidden cases
                    tr = dict(tr, passed=False)
                    st["last_test"] = tr
                    previous = st["previous"] = {"code": code, "test_output": "I test di accettazione passano, ma un oracolo indipendente con casi "
                                                 "nascosti ha trovato %s casi sbagliati: rileggi TUTTE le regole della specifica (tipi, casi limite, "
                                                 "nessun caso speciale per i valori dei test)." % orc.get("mismatches", "?")}
                    previous = st["previous"] = _from_best(st, mid, previous, "oracolo nascosto: %s casi sbagliati" % orc.get("mismatches", "?"))
                    knowledge.add_failure(mid, "ORACLE_MISMATCH", "%s: test verdi ma oracolo indipendente fallito; la regola di tipo deve accettare solo int e rifiutare bool e non-int, senza rivelare i casi nascosti." % spec["function"], mission.get("tags", []))
                    st["history"][-1]["failure_signature"] = "ORACLE_MISMATCH:%s" % orc.get("mismatches")
                    _outcome(st, mid, False)
                    # MA3-F17: alternate authors on the oracle path too - agent-b never patches its own patch
                    last_author = (messages.get(impl_msg_id) or {}).get("from")
                    st["phase"] = "DIAGNOSE" if st["attempt"] < max_attempts and last_author != "agent-b" else "IMPLEMENT"
                    cp.save()
                    continue
            if tr.get("refused") == "CONFINEMENT_NOT_QUALIFIED":
                final = {"outcome": "QUARANTINE", "reason": "CONFINEMENT_NOT_QUALIFIED"}
                break
            if not tr.get("passed"):
                details = (tr.get("summary") or {}).get("details") or []
                out = agents.compact_failures(details) or json.dumps(tr.get("violations") or tr.get("stderr_tail"))[:1500]
                sig = (out.strip().splitlines() or ["?"])[-1][:160]
                knowledge.add_failure(mid, sig, "%s: caso fallito '%s' (tentativo %d)." % (spec["function"], sig, st["attempt"]), mission.get("tags", []))
                previous = st["previous"] = _from_best(st, mid, {"code": code, "test_output": out}, out)
                st["history"][-1]["failure_signature"] = sig
                _outcome(st, mid, False)
                # alternate authors: after a failed patch by agent-b, agent-a re-implements (with B's analysis already in
                # `previous` via the diagnosis message); avoids B looping on its own patches.
                last_author = (messages.get(impl_msg_id) or {}).get("from")
                if st["attempt"] >= max_attempts or last_author == "agent-b":
                    st["phase"] = "IMPLEMENT"
                    if last_author == "agent-b" and st.get("last_review_msg_id"):
                        an = messages.get(st["last_review_msg_id"]) or {}
                        previous = st["previous"] = dict(previous, review={"analysis": (an.get("content") or "")[:1200]}, review_msg_id=an.get("msg_id"))
                else:
                    st["phase"] = "DIAGNOSE"
                cp.save()
                continue
            _outcome(st, mid, True)
            _preserve(st, mission, mt, impl_msg_id)
            st["phase"] = "REVIEW"
            cp.save()
        # ---- 9. error-guided correction: Agent B diagnoses A's failing code and proposes a corrected version (a PATCH
        #         authored by agent-b). The patch is verified by the same confined tests and then reviewed by agent-a,
        #         so the final approver is never the author of the code under review.
        if st["phase"] == "DIAGNOSE":
            impl = messages.get(impl_msg_id)
            dprompt = agents.patch_prompt(spec, impl, previous["test_output"], stage_tests())
            dres = agents.infer("agent-b", dprompt, timeout=budget["inference_timeout_s"], num_predict=900)
            if _resource_wait(st, dres, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            analysis, patch, cid = agents.split_patch(dres.get("response_text")) if dres.get("success") else ("", "", "")
            causal = cid == impl["content_sha256"][:8]
            dm = _post(mid, "agent-b", "agent-a", "DIAGNOSIS", analysis or (dres.get("error") or "")[:600],
                               in_reply_to=[impl_msg_id, st["history"][-1].get("test_msg_id")],
                               meta={"model": agents.IDENTITIES["agent-b"]["model"], "prompt_sha256": dres.get("prompt_sha256"),
                                     "reviewed_content_sha256": impl["content_sha256"], "hash_cited_correctly": causal, "wall_s": dres.get("wall_seconds"),
                                     "prompt_embeds_impl": agents.numbered(impl["content"]) in dprompt, "patch_proposed": bool(patch)})
            st["last_review_msg_id"] = dm["msg_id"]
            usable = bool(patch) and common.sha256_text(patch) != impl["content_sha256"] and st["attempt"] < max_attempts
            st["history"].append({"diagnosis_msg_id": dm["msg_id"], "issues": analysis.count("\n") + 1 if analysis else 0, "hash_cited": causal,
                                  "patch_proposed": bool(patch), "patch_used": usable, "reviewer_error": dres.get("error")})
            if usable:
                st["attempt"] += 1
                pm = _post(mid, "agent-b", "jarvis", "IMPLEMENTATION", patch, in_reply_to=[dm["msg_id"], impl_msg_id],
                                   meta={"model": agents.IDENTITIES["agent-b"]["model"], "attempt": st["attempt"], "kind": "PATCH_OF", "patch_of": impl["content_sha256"]})
                impl_msg_id = st["impl_msg_id"] = pm["msg_id"]
                st["code"] = patch
                st["phase"] = "TEST"
            else:
                previous = st["previous"] = dict(previous, review={"analysis": analysis}, review_msg_id=dm["msg_id"])
                st["phase"] = "IMPLEMENT"
            cp.save()
            continue
        # ---- 11. review by the OTHER identity (agent-b reviews agent-a's code; agent-a reviews agent-b's patch)
        if st["phase"] == "REVIEW":
            impl = messages.get(impl_msg_id)
            reviewer = "agent-a" if impl["from"] == "agent-b" else "agent-b"
            summary = "PASS %d/%d test" % (st["last_test"]["summary"]["tests_run"], st["last_test"]["summary"]["tests_run"])
            rprompt = agents.reviewer_prompt(spec, impl, summary)
            rres = agents.infer(reviewer, rprompt, json_mode=True, timeout=budget["inference_timeout_s"], num_predict=700,
                                cache=st["review_round"] == 0 or not (st["history"] and st["history"][-1].get("unbound_approve")))
            if _resource_wait(st, rres, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            review = agents.parse_review(rres.get("response_text")) if rres.get("success") else None
            if review and rres.get("success"):
                try:
                    raw_review = json.loads(rres.get("response_text") or "")
                except ValueError:
                    raw_review = {}
                if isinstance(raw_review, dict):
                    for extra in ("counterexample", "counterexample_test", "reviewer_kind"):
                        if extra in raw_review:
                            review[extra] = raw_review[extra]
            causal = bool(review) and review["code_id"] == impl["content_sha256"][:8]
            rm = _post(mid, reviewer, impl["from"], "REVIEW", json.dumps(review or {"unparsed": (rres.get("response_text") or rres.get("error") or "")[:600]}, ensure_ascii=False),
                               in_reply_to=[impl_msg_id], meta={"model": agents.IDENTITIES[reviewer]["model"], "prompt_sha256": rres.get("prompt_sha256"),
                                                                "reviewed_content_sha256": impl["content_sha256"], "hash_cited_correctly": causal,
                                                                "wall_s": rres.get("wall_seconds"), "prompt_embeds_impl": agents.numbered(impl["content"]) in rprompt})
            st["last_review_msg_id"] = rm["msg_id"]
            st["review_round"] += 1
            st["history"].append({"review_round": st["review_round"], "review_msg_id": rm["msg_id"], "reviewer": reviewer, "author": impl["from"], "verdict": (review or {}).get("verdict"),
                                  "issues": len((review or {}).get("issues", [])), "hash_cited": causal, "reviewer_error": rres.get("error"), "cached": bool(rres.get("cached")),
                                  "spec_check": policy.review_against_spec(review, st["last_test"].get("passed"), (st.get("last_oracle") or {}).get("passed"))})
            if st["history"][-1]["spec_check"].get("incompatible") and st.get("best_candidate") == impl["content_sha256"]:
                cands = candidates.contradictions(review, spec["contract"], "test %s; oracolo nascosto superato" % summary)
                candidates.annotate("minimum-loop", st.get("cand_key") or mid, contradictions=cands, contradicting_review_msg_id=rm["msg_id"])
                _event(event="BEST_CANDIDATE_CONTRADICTED", task=_CTX.get("task_id"), issues=len(cands))
            if rm["from"] == impl["from"]:
                final = {"outcome": "QUARANTINE", "reason": "SELF_APPROVAL_REFUSED"}
                break
            # Approval = verdict APPROVE from a different identity on tests that passed. The code_id echo is a comprehension
            # metric (recorded); the causal dependency itself is proven by the recomputable prompt hash over A's message.
            if review and review.get("counterexample"):
                cex_tests = mt["acceptance_tests"] + "\n" + str(review.get("counterexample_test") or "")
                recheck = confine.run_tests(spec["module"], impl["content"], cex_tests, timeout_s=budget["test_timeout_s"]) if review.get("counterexample_test") else {"passed": False}
                if policy.counterexample_blocks(review, recheck):
                    st["history"][-1]["counterexample_blocked"] = True
                    _event(event="COUNTEREXAMPLE_BLOCKED", task=_CTX.get("task_id"), code_sha256=impl["content_sha256"])
                    previous = st["previous"] = {"code": impl["content"], "review": review, "review_msg_id": rm["msg_id"],
                                                 "test_output": "Controesempio riproducibile: il candidato non puo' essere approvato."}
                    st["phase"] = "IMPLEMENT"
                    cp.save()
                    continue
            if review and str(review.get("reviewer_kind") or "").upper() == "VEGETA":
                native = native_review_status()
                artifact = common.sha256_text(st.get("code") or "")
                current = {"oid": mission.get("oid") or artifact, "mission_id": mid, "task_id": _CTX.get("task_id"),
                           "attempt": st.get("attempt"), "artifact_sha256": artifact,
                           "contract_sha256": mt.get("contract_sha256"),
                           "claim_token_sha256": receipts.digest((_CTX.get("token") or "").encode()) if _CTX.get("token") else None,
                           "report_sha256": (st.get("last_oracle") or {}).get("code_sha256") or artifact}
                persisted = readback_independent_review(mid, st.get("attempt"))
                if not independent_decision_ok(persisted, current):
                    final = {"outcome": "QUARANTINE", "reason": "NATIVE_REVIEW_PENDING", "native": native}
                    break
            if review and review["verdict"] == "APPROVE" and causal and not st["history"][-1]["spec_check"].get("incompatible"):
                final = {"outcome": "INTEGRATE", "impl_msg_id": impl_msg_id, "review_msg_id": rm["msg_id"], "author": impl["from"], "reviewer": reviewer}
                break
            if review and review["verdict"] == "APPROVE" and st["history"][-1]["spec_check"].get("incompatible"):
                _event(event="APPROVE_WITH_CONTRADICTORY_ISSUES", task=_CTX.get("task_id"), review_msg_id=rm["msg_id"])
            if review and review["verdict"] == "APPROVE" and not causal:
                # MA-REVIEW-BIND-01: an APPROVE that does not cite the exact code_id is not a decision about THIS code.
                st["history"][-1]["unbound_approve"] = True
                if st["review_round"] < budget["review_rounds"]:
                    st["phase"] = "REVIEW"
                    cp.save()
                    continue
                final = {"outcome": "QUARANTINE", "reason": "REVIEW_UNBOUND", "impl_msg_id": impl_msg_id, "review_msg_id": rm["msg_id"]}
                break
            # Reviews that contradict the specification: the code already passed the acceptance tests AND the hidden oracle.
            # One automatic adjudication by a third identity (agent-c, different model). Its APPROVE is a review by a
            # non-author; its REQUEST_CHANGES keeps the veto. Never more than once per mission run.
            if review and not st.get("adjudicated") and (st.get("last_oracle") or {}).get("passed"):
                st["adjudicated"] = True
                aprompt = agents.adjudication_prompt(spec, impl, review, "test %s; oracolo %s/%s casi nascosti corretti" % (
                    summary, st["last_oracle"].get("cases"), st["last_oracle"].get("cases")))
                ares = agents.infer("agent-c", aprompt, json_mode=True, timeout=budget["inference_timeout_s"], num_predict=500)
                if _resource_wait(st, ares, mid, cp):
                    st["adjudicated"] = False
                    final = st.get("resource_final")
                    if final:
                        break
                    continue
                adj = agents.parse_review(ares.get("response_text")) if ares.get("success") else None
                am = _post(mid, "agent-c", "jarvis", "ADJUDICATION", json.dumps(adj or {"unparsed": (ares.get("response_text") or ares.get("error") or "")[:400]}, ensure_ascii=False),
                                   in_reply_to=[impl_msg_id, rm["msg_id"]], meta={"model": agents.IDENTITIES["agent-c"]["model"], "prompt_sha256": ares.get("prompt_sha256"),
                                                                                  "reviewed_content_sha256": impl["content_sha256"],
                                                                                  "hash_cited_correctly": bool(adj) and adj["code_id"] == impl["content_sha256"][:8]})
                st["history"].append({"adjudication_msg_id": am["msg_id"], "verdict": (adj or {}).get("verdict"), "author": impl["from"], "adjudicator": "agent-c"})
                if st.get("best_candidate") == impl["content_sha256"]:
                    candidates.annotate("minimum-loop", st.get("cand_key") or mid, arbitration={"msg_id": am["msg_id"], "verdict": (adj or {}).get("verdict"), "by": "agent-c"})
                cp.save()
                if adj and adj["verdict"] == "APPROVE" and impl["from"] != "agent-c" and adj["code_id"] == impl["content_sha256"][:8]:
                    final = {"outcome": "INTEGRATE", "impl_msg_id": impl_msg_id, "review_msg_id": am["msg_id"], "author": impl["from"],
                             "reviewer": "agent-c", "dissent_msg_id": rm["msg_id"]}
                    break
            if st["review_round"] >= budget["review_rounds"] or st["attempt"] >= max_attempts:
                final = {"outcome": "QUARANTINE", "reason": "REVIEW_NOT_APPROVED" if review else "REVIEW_UNPARSEABLE",
                         "impl_msg_id": impl_msg_id, "review_msg_id": rm["msg_id"]}
                break
            previous = st["previous"] = {"code": impl["content"], "review": review or {"note": "revisione non interpretabile: ricontrolla la specifica"},
                                         "review_msg_id": rm["msg_id"]}
            st["phase"] = "IMPLEMENT"
            cp.save()
            continue
    b = candidates.best("minimum-loop", st.get("cand_key") or mid)
    if final and final.get("outcome") != "INTEGRATE" and b and b.get("spec_sha256") == _spec_sha(mt):
        final = dict(final, best_candidate={"code_sha256": b["code_sha256"], "attempt": b["attempt"], "impl_msg_id": b["impl_msg_id"],
                                            "status": "PRESERVED_NOT_APPROVED", "contradictions": len(b.get("contradictions") or [])})
        _event(event="BEST_CANDIDATE_KEPT_AT_QUARANTINE", task=_CTX.get("task_id"), code_sha256=b["code_sha256"])
    st["final"] = final
    cp.save()
    return final


def _child_snapshot(cp, dep_id):
    """Recover the prerequisite child from the live ACTIVE state or from its persisted bucket."""
    st = cp.data.get("state") or {}
    if st.get("active_child") == dep_id:
        return st
    return ((st.get("child_buckets") or {}).get(dep_id) or {})


def _persisted_artifact_bytes(mission, child):
    """Authoritative persisted artifact: verified training file, then integrated generated file."""
    module = (child or {}).get("module")
    if not module:
        return None
    verified = common.state_dir() / "verified" / mission["mission_id"] / (module + ".py")
    if verified.is_file():
        return verified.read_text(encoding="utf-8")
    generated = GENERATED_DIR / (module + ".py")
    if generated.is_file() and mission.get("integration_authorized"):
        return generated.read_text(encoding="utf-8")
    return None


def _persisted_child_receipt(mission, child):
    path = common.state_dir() / "verified" / mission["mission_id"] / ("receipt_" + child["microtask_id"] + ".json")
    return common.read_json(path, None) if path.is_file() else None


def current_receipt_expected(mission, child, code, attempt, claim_token=None):
    """Expectations recomputed from current catalog, oracle, artifact and claim. Never copied from the receipt."""
    vec = _oracle_for(mission, child)
    expected = {"mission_id": mission["mission_id"], "microtask_id": child["microtask_id"],
                "spec_sha256": _spec_sha(child), "tests_sha256": common.sha256_text(child.get("acceptance_tests") or ""),
                "oracle_sha256": receipts.digest(vec) if vec else "0" * 64,
                "code_sha256": common.sha256_text(code), "attempt": attempt}
    if claim_token:
        expected["claim_token_sha256"] = receipts.digest(claim_token.encode() if isinstance(claim_token, str) else claim_token)
    return expected


def _dependency_verified(cp, mission, dep_id, recorded):
    """A descendant unlocks only when the prerequisite receipt still verifies against current bytes and outcome."""
    if not recorded or recorded.get("outcome") not in ("INTEGRATE", "VERIFIED_TRAINING"):
        return False
    child = next((m for m in mission["microtasks"] if m["microtask_id"] == dep_id), None)
    if child is None:
        return False
    receipt = cp.get(_child_step(mission, child, "11b_receipt"))
    if not receipt or receipt.get("mac") != recorded.get("receipt_mac"):
        return False
    snap = _child_snapshot(cp, dep_id)
    persisted = _persisted_artifact_bytes(mission, child)
    if persisted is None:
        return False
    code = persisted
    if not code or common.sha256_text(code) != recorded.get("code_sha256") or receipt.get("code_sha256") != recorded.get("code_sha256"):
        return False
    if snap.get("code") and common.sha256_text(snap.get("code")) != common.sha256_text(persisted):
        return False
    attempt = snap.get("attempt")
    if type(attempt) is not int or attempt < 1:
        return False
    if recorded.get("attempt") != attempt or receipt.get("attempt") != attempt:
        return False
    stored = _persisted_child_receipt(mission, child)
    if not stored or stored.get("mac") != receipt.get("mac") or stored.get("attempt") != attempt:
        return False
    if stored.get("code_sha256") != recorded.get("code_sha256"):
        return False
    expected = current_receipt_expected(mission, child, code, attempt)
    recorded_claim = recorded.get("claim_token_sha256")
    if recorded_claim:
        expected["claim_token_sha256"] = recorded_claim
    if _CTX.get("token"):
        current_claim = receipts.digest(_CTX["token"].encode())
        expected["claim_token_sha256"] = current_claim if not recorded_claim or recorded_claim == current_claim else recorded_claim
        if recorded_claim and recorded_claim != current_claim and not _recovery_lineage_ok(mission["mission_id"], recorded_claim, current_claim):
            return False
        if recorded_claim and recorded_claim != current_claim:
            expected["claim_token_sha256"] = recorded_claim
    try:
        receipts.verify(receipt, expected=expected)
    except receipts.ReceiptRejected:
        return False
    if child.get("contract_sha256") and recorded.get("contract_sha256") != child.get("contract_sha256"):
        return False
    return True


def _recovery_lineage_ok(mission_id, previous_claim, current_claim):
    """A later claim may consume an earlier receipt only after a recorded takeover of that exact previous claim."""
    path = common.state_dir() / "recovery_lineage.jsonl"
    if not path.is_file():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if (rec.get("mission_id") == mission_id and rec.get("event") == "CLAIM_TAKEOVER"
                and rec.get("previous_claim_sha256") == previous_claim
                and rec.get("current_claim_sha256") == current_claim):
            return True
    return False


def reconcile_after_interrupt(mission_id):
    """Compare Git marker, queue state, ledger and integration journal after an interruption. Read-only."""
    journal = common.state_dir() / "integration_journal.jsonl"
    events = []
    if journal.is_file():
        for line in journal.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    mine = [e for e in events if e.get("mission_id") == mission_id]
    intent = [e for e in mine if e.get("event") == "INTENT"]
    committed = [e for e in mine if e.get("event") == "COMMITTED"]
    qrec = None
    try:
        qrec = queue().get(task_id_for(mission_id))
    except Exception:
        qrec = None
    marker = "[%s]" % mission_id
    rc, log = _git("log", "--format=%H", "--grep", marker, "--fixed-strings")
    git_error = rc != 0
    git_hits = [x for x in log.split() if len(x) == 40] if rc == 0 else []
    dangling = bool(intent) and not committed
    return {"mission_id": mission_id, "journal_intent": len(intent), "journal_committed": len(committed),
            "queue_state": (qrec or {}).get("state"), "git_commits": git_hits[:5], "git_error": git_error,
            "dangling_intent": dangling, "duplicate_commits": (not git_error) and len(git_hits) > 1,
            "cross_store": "RECONCILIATION_ONLY",
            "transactional": "QUEUE_CAS_ONLY",
            "residual": "Git commit and queue transition are not one atomic store"}


def _dependency_order(microtasks):
    from .mission_factory import validate_dag
    kids = [{"microtask_id": mt["microtask_id"], "depends_on": mt.get("depends_on") or []} for mt in microtasks]
    validate_dag(kids)
    by_id = {mt["microtask_id"]: mt for mt in microtasks}
    seen, order = set(), []

    def walk(cid):
        if cid in seen:
            return
        for dep in by_id[cid].get("depends_on") or []:
            walk(dep)
        seen.add(cid)
        order.append(by_id[cid])

    for mt in microtasks:
        walk(mt["microtask_id"])
    return order


_CHILD_KEEP = ("dependency_receipts", "child_buckets", "resumes")


def _activate_child_state(cp, microtask_id):
    """Keep one execution bucket per child so restart resumes the same identity without repeating a finished child."""
    st = cp.data["state"]
    buckets = st.setdefault("child_buckets", {})
    current = st.get("active_child")
    if current == microtask_id:
        return
    if current:
        buckets[current] = {k: v for k, v in st.items() if k not in _CHILD_KEEP and k != "active_child"}
    restored = dict(buckets.get(microtask_id) or {})
    for k in list(st):
        if k not in _CHILD_KEEP:
            st.pop(k, None)
    st.update(restored)
    st["active_child"] = microtask_id
    st["dependency_receipts"] = st.get("dependency_receipts") or cp.data["state"].get("dependency_receipts") or {}
    cp.save()


def _spec_sha(mt):
    return integrity.canonical_sha({k: v for k, v in mt.items() if k not in ("budget", "original_budget")})


def expected_receipt(cp, mission, mt, final, token, code):
    """Recompute every bound value from CURRENT state (catalog, message log, checkpoint, claim, bytes to integrate)."""
    st = cp.data["state"]
    impl = messages.get(final["impl_msg_id"]) or {}
    rev = messages.get(final["review_msg_id"]) or {}
    try:
        body = json.loads(rev.get("content") or "{}")
    except ValueError:
        body = {}
    verdict = body.get("verdict")
    code_sha = common.sha256_text(code)
    # MA-REVIEW-BIND-01: the decision must point at the exact implementation bytes, from a different identity.
    if rev.get("kind") not in ("REVIEW", "ADJUDICATION"):
        raise receipts.ReceiptRejected("REVIEW_KIND")
    if final["impl_msg_id"] not in (rev.get("in_reply_to") or []):
        raise receipts.ReceiptRejected("REVIEW_NOT_REPLY_TO_IMPLEMENTATION")
    if (rev.get("meta") or {}).get("reviewed_content_sha256") != code_sha or impl.get("content_sha256") != code_sha:
        raise receipts.ReceiptRejected("REVIEW_NOT_ON_THESE_BYTES")
    if str(body.get("code_id", "")).lower()[:8] != code_sha[:8]:
        raise receipts.ReceiptRejected("REVIEW_CODE_ID_MISMATCH")
    if rev.get("from") == impl.get("from"):
        raise receipts.ReceiptRejected("SELF_APPROVAL")
    lt, lo = st.get("last_test") or {}, st.get("last_oracle") or {}
    if lt.get("code_sha256") != code_sha or lo.get("code_sha256") != code_sha or not lt.get("passed") or not lo.get("passed"):
        raise receipts.ReceiptRejected("RESULTS_NOT_ON_THESE_BYTES")
    vec = _oracle_for(mission, mt)
    return {"mission_id": mission["mission_id"], "microtask_id": mt["microtask_id"], "spec_sha256": _spec_sha(mt),
            "tests_sha256": common.sha256_text(mt["acceptance_tests"]),
            "oracle_sha256": receipts.digest(vec) if vec else "0" * 64, "attempt": st.get("attempt"),
            "author": impl.get("from"), "impl_msg_id": final["impl_msg_id"], "code_sha256": common.sha256_text(code),
            "test_result_sha256": receipts.digest((st.get("last_test") or {}).get("summary")),
            "oracle_result_sha256": receipts.digest({k: (st.get("last_oracle") or {}).get(k) for k in ("passed", "cases", "mismatches", "code_sha256", "vectors_sha256")}),
            "reviewer": rev.get("from"), "review_msg_id": final["review_msg_id"], "review_verdict": verdict,
            "claim_token_sha256": receipts.digest(token.encode())}


def native_review_status():
    """Native VEGETA review stays PENDING. A local string verdict is not an authenticated transport."""
    return {"status": "PENDING", "verdict": None, "reason": "NATIVE_REVIEW_UNAVAILABLE",
            "gate": "CLOSED", "transport": "UNAVAILABLE",
            "required": ["authenticated VEGETA identity", "OID pin", "scope", "attempt", "claim", "report digest"],
            "owner_intervention": "admit a distinct VEGETA reviewer through existing principal_admission; do not invent credentials"}


REVIEW_SERVICE_IDS = frozenset({"vegeta"})
REVIEW_SCOPE = "independent_review"
REVIEW_BINDING = ("oid", "mission_id", "task_id", "artifact_sha256", "contract_sha256", "attempt",
                  "claim_token_sha256", "report_sha256")
DECISION_FIELDS = REVIEW_BINDING + ("scope", "verdict", "reviewer", "implementer", "accepted", "at")


def _review_store():
    return common.state_dir() / "independent_reviews.jsonl"


def readback_independent_review(mission_id, attempt):
    """F2 readback of the persisted independent decision for the same attempt."""
    path = _review_store()
    if not path.is_file():
        return None
    found = None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("mission_id") == mission_id and rec.get("attempt") == attempt:
            found = rec
    return found


def independent_decision_ok(rec, current):
    """A persisted independent decision is usable only when its MAC and current binding still match."""
    if not isinstance(rec, dict) or not rec.get("accepted") or not isinstance(current, dict):
        return False
    body = {k: rec.get(k) for k in DECISION_FIELDS}
    try:
        receipts.verify_local_mac(body, rec.get("decision_mac"))
    except receipts.ReceiptRejected:
        return False
    if any(rec.get(k) in (None, "") for k in REVIEW_BINDING):
        return False
    for key in REVIEW_BINDING:
        if current.get(key) is not None and rec.get(key) != current.get(key):
            return False
    return rec.get("scope") == REVIEW_SCOPE


def accept_native_review(principal, record, current=None):
    """Authenticated independent review. Reuses AdmittedPrincipal. A textual ACCEPT is never authority."""
    from jarvis_v1.principal_admission import AdmittedPrincipal, AdmissionDenied, PROOF_SESSION, PROOF_TASK_CLAIM
    if not isinstance(principal, AdmittedPrincipal):
        return {"accepted": False, "reason": "REVIEWER_NOT_ADMITTED", "gate": "CLOSED"}
    try:
        principal.check(full=True)
    except AdmissionDenied as e:
        return {"accepted": False, "reason": e.reason, "gate": "CLOSED"}
    subject = str(principal.subject or "").lower()
    service_id = str(principal.service_id or "").lower()
    if principal.proof_kind == PROOF_TASK_CLAIM or principal.policy_class == "owner" or subject in (
            "jarvis", "producer", "agent-a", "agent-b", "owner"):
        return {"accepted": False, "reason": "REVIEWER_NOT_INDEPENDENT", "gate": "CLOSED"}
    if principal.proof_kind == "SERVICE_DELEGATION":
        if service_id not in REVIEW_SERVICE_IDS:
            return {"accepted": False, "reason": "REVIEWER_ROLE_NOT_AUTHORIZED", "gate": "CLOSED"}
    elif principal.proof_kind != PROOF_SESSION or principal.policy_class == "owner":
        return {"accepted": False, "reason": "REVIEWER_ROLE_NOT_AUTHORIZED", "gate": "CLOSED"}
    if REVIEW_SCOPE not in (principal.requested_kinds or ()):
        return {"accepted": False, "reason": "REVIEW_SCOPE_NOT_GRANTED", "gate": "CLOSED"}
    required = REVIEW_BINDING + ("scope", "implementer")
    if not isinstance(record, dict) or any(record.get(k) in (None, "") for k in required):
        return {"accepted": False, "reason": "REVIEW_BINDING_INCOMPLETE", "gate": "CLOSED"}
    if record.get("scope") != REVIEW_SCOPE:
        return {"accepted": False, "reason": "REVIEW_SCOPE_MISMATCH", "gate": "CLOSED"}
    if str(record.get("implementer") or "").lower() in (subject, service_id, "service:" + service_id):
        return {"accepted": False, "reason": "REVIEWER_IS_IMPLEMENTER", "gate": "CLOSED"}
    if principal.task_id and principal.task_id != record.get("task_id"):
        return {"accepted": False, "reason": "REVIEW_TASK_MISMATCH", "gate": "CLOSED"}
    current = current or {}
    if any(current.get(k) in (None, "") for k in REVIEW_BINDING):
        return {"accepted": False, "reason": "CURRENT_PROVENANCE_REQUIRED", "gate": "CLOSED"}
    for key in REVIEW_BINDING:
        if current.get(key) != record.get(key):
            return {"accepted": False, "reason": "REVIEW_PROVENANCE_MISMATCH:" + key, "gate": "CLOSED"}
    decision = {k: record[k] for k in REVIEW_BINDING}
    decision.update({"scope": record["scope"], "verdict": record.get("verdict"), "reviewer": principal.describe(),
                     "implementer": record["implementer"], "accepted": True, "at": common.now_iso()})
    decision["decision_mac"] = receipts.local_mac({k: decision[k] for k in DECISION_FIELDS})
    common.append_jsonl(_review_store(), decision)
    readback = readback_independent_review(record["mission_id"], record["attempt"])
    if not independent_decision_ok(readback, current) or readback.get("decision_mac") != decision["decision_mac"]:
        return {"accepted": False, "reason": "F2_READBACK_FAILED", "gate": "CLOSED"}
    return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT", "decision": decision, "f2": readback}


def knowledge_success_allowed(item, receipt, expected=None):
    """SUCCESS/VERIFIED_REUSE requires a receipt verified against current expectations, not against itself."""
    if not (item and item.get("outcome") in ("INTEGRATE", "VERIFIED_TRAINING", "VERIFIED_REUSE")):
        return False
    if not isinstance(receipt, dict) or not receipts._is_hex64(receipt.get("mac")) or not isinstance(expected, dict) or not expected:
        return False
    try:
        receipts.verify(receipt, expected=expected)
    except receipts.ReceiptRejected:
        return False
    return True


def _child_step(mission, mt, name):
    if len(mission.get("microtasks") or []) <= 1:
        return name
    return mt["microtask_id"] + ":" + name


def issue_receipt(cp, mission, mt, final, token):
    def do():
        exp = expected_receipt(cp, mission, mt, final, token, cp.data["state"]["code"])
        if exp["code_sha256"] != (messages.get(final["impl_msg_id"]) or {}).get("content_sha256"):
            raise receipts.ReceiptRejected("CODE_NOT_THE_REVIEWED_MESSAGE")
        if not (cp.data["state"].get("last_oracle") or {}).get("passed"):
            raise receipts.ReceiptRejected("ORACLE_NOT_PASSED")
        return receipts.issue(**exp)
    return step(cp, _child_step(mission, mt, "11b_receipt"), do)


def integrate(cp, mission, mt, final, token):
    mid = mission["mission_id"]
    code = cp.data["state"]["code"]
    target = GENERATED_DIR / (mt["module"] + ".py")
    ttarget = GENERATED_DIR / "tests" / ("test_" + mt["module"] + ".py")
    marker = "[%s]" % mt["microtask_id"]

    def do():
        receipt = cp.get(_child_step(mission, mt, "11b_receipt"))
        with integrity.integration_lock(REPO_ROOT):                       # one integrator at a time, across processes
            queue().assert_claim(cp.data["task_id"], token)                # fencing: our claim must still be the record's claim
            try:
                receipts.verify(receipt, expected=expected_receipt(cp, mission, mt, final, token, code))
            except receipts.ReceiptRejected as e:
                return {"refused": "RECEIPT_" + e.reason}
            rc, log = _git("log", "--format=%H", "--grep", marker, "--fixed-strings")
            shas = [x for x in log.split() if len(x) == 40] if rc == 0 else []
            if shas:
                # MA-REVIEW-BIND-01: idempotent only for the SAME receipt (attempt, bytes, decision); otherwise refuse.
                for sha in shas:
                    rc2, body = _git("log", "-1", "--format=%B", sha)
                    if "receipt_mac=%s" % receipt["mac"] in body:
                        rel = str(target.relative_to(REPO_ROOT)).replace("\\", "/")
                        rc3, blob = _git("show", "%s:%s" % (sha, rel))
                        if rc3 == 0 and blob.replace("\r\n", "\n").endswith(code.replace("\r\n", "\n").strip()):
                            return {"commit": sha, "idempotent_skip": True, "verified_receipt_mac": True, "verified_bytes": True}
                        return {"refused": "MARKER_BYTES_MISMATCH", "commit": sha}
                return {"refused": "MARKER_OTHER_RECEIPT", "commits": shas[:5]}
            _effect_guard()
            rc_idx, staged = _git("diff", "--cached", "--name-only")
            if rc_idx != 0:
                return {"refused": "INDEX_UNREADABLE", "log": staged[-200:]}
            allowed = set(mt.get("files_allowed") or []) | {
                "server/jarvis_v1/minimum/generated/tests/test_%s.py" % mt["module"],
                "server/jarvis_v1/minimum/generated/__init__.py",
                "server/jarvis_v1/minimum/generated/tests/__init__.py"}
            unrelated = [p.replace("\\", "/") for p in staged.splitlines() if p.strip() and p.replace("\\", "/") not in allowed]
            if unrelated:
                return {"refused": "UNRELATED_STAGED_FILES", "files": unrelated[:8]}
            journal = common.state_dir() / "integration_journal.jsonl"
            common.append_jsonl(journal, {"at": common.now_iso(), "event": "INTENT", "mission_id": mid,
                                          "microtask_id": mt["microtask_id"], "code_sha256": common.sha256_text(code),
                                          "receipt_mac": receipt.get("mac")})
            if not mission.get("integration_authorized"):
                vdir = common.state_dir() / "verified" / mid
                vdir.mkdir(parents=True, exist_ok=True)
                (vdir / (mt["module"] + ".py")).write_text(code, encoding="utf-8")
                common.atomic_write_json(vdir / ("receipt_" + mt["microtask_id"] + ".json"), receipt)
                common.atomic_write_json(vdir / "receipt.json", receipt)
                return {"training_verified": str(vdir), "commit": None}
            recheck = confine.run_tests(mt["module"], code, mt["acceptance_tests"])
            if not recheck.get("passed"):
                return {"refused": "RECHECK_FAILED", "summary": recheck.get("summary")}
            (GENERATED_DIR / "tests").mkdir(parents=True, exist_ok=True)
            for p, header in ((GENERATED_DIR / "__init__.py", '"""CANDIDATE code produced by the local workforce. Never imported by operational services."""\n'),
                              (GENERATED_DIR / "tests" / "__init__.py", "")):
                if not p.exists():
                    p.write_text(header, encoding="utf-8")
            head = ('"""%s — written by %s (code sha %s), reviewed by %s; acceptance tests + independent oracle passed in AppContainer.\n'
                    'Mission %s, attempt %s, impl %s, review %s, receipt mac %s. CANDIDATE: not loaded by services until qualified."""\n') % (
                mission["title"], receipt["author"], receipt["code_sha256"][:12], receipt["reviewer"], mid, receipt["attempt"],
                receipt["impl_msg_id"], receipt["review_msg_id"], receipt["mac"][:16])
            target.write_text(head + code, encoding="utf-8")
            tests = mt["acceptance_tests"].replace("from %s import" % mt["module"], "from jarvis_v1.minimum.generated.%s import" % mt["module"])
            ttarget.write_text(tests, encoding="utf-8")
            rels = [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in
                    (target, ttarget, GENERATED_DIR / "__init__.py", GENERATED_DIR / "tests" / "__init__.py")]
            rc, log = _git("add", "--", *rels)
            if rc != 0:
                return {"refused": "GIT_ADD", "log": log[-400:]}
            msg = "%s %s %s\n\nLocal workforce mission. Author %s, reviewer %s, attempt %s. Verifier: AppContainer tests + independent oracle.\nimpl=%s review=%s receipt_mac=%s premium_calls=0" % (
                mid, mission["title"], marker, receipt["author"], receipt["reviewer"], receipt["attempt"], receipt["impl_msg_id"], receipt["review_msg_id"], receipt["mac"])
            _effect_guard()
            queue().assert_claim(cp.data["task_id"], token)
            rc, log = _git("commit", "-m", msg, timeout=300)
            if rc != 0:
                _git("reset", "-q", "HEAD", "--", *rels)
                for p in (target, ttarget):
                    p.unlink(missing_ok=True)
                return {"refused": "GIT_COMMIT", "log": log[-600:]}
            rc, sha = _git("rev-parse", "HEAD")
            if os.environ.get("NEXUS_MIN_CRASH_IN_INTEGRATE") == "after_commit":
                _event(event="SIMULATED_CRASH", after="git commit, before checkpoint", task=mid)
                os._exit(18)
            common.append_jsonl(journal, {"at": common.now_iso(), "event": "COMMITTED", "mission_id": mid,
                                          "commit": sha.strip(), "receipt_mac": receipt.get("mac")})
            return {"commit": sha.strip(), "files": rels}
    return step(cp, _child_step(mission, mt, "12_integrate"), do)


def quarantine(cp, mission, final):
    def do():
        qdir = common.state_dir() / "quarantine" / mission["mission_id"]
        qdir.mkdir(parents=True, exist_ok=True)
        (qdir / "last_code.py").write_text(cp.data["state"].get("code") or "", encoding="utf-8")
        b = candidates.best("minimum-loop", cp.data["state"].get("cand_key") or mission["mission_id"])
        if b and b.get("code_sha256") == cp.data["state"].get("best_candidate"):
            (qdir / "best_verified_candidate.py").write_text(b["code"], encoding="utf-8")   # preserved, NOT approved
        common.atomic_write_json(qdir / "reason.json", final)
        return {"quarantine_dir": str(qdir)}
    mt = (mission.get("microtasks") or [{}])[0]
    return step(cp, _child_step(mission, mt, "12_quarantine"), do)


def _consume_admission(mission):
    """Re-validate every child, oracle, path and import at consumption, before any microtask effect."""
    from .mission_factory import SAFE_IMPORTS, validate_dag
    kids = mission.get("microtasks") or []
    if not kids:
        return "NO_MICROTASKS"
    try:
        validate_dag([{"microtask_id": mt.get("microtask_id"), "depends_on": mt.get("depends_on") or []} for mt in kids])
    except Exception as e:  # noqa: BLE001
        return "DAG_" + str(e)[:80]
    for mt in kids:
        if not mt.get("microtask_id") or not mt.get("files_allowed") or not mt.get("acceptance_tests") or not mt.get("function"):
            return "CHILD_INCOMPLETE:" + str(mt.get("microtask_id"))
        for path in mt.get("files_allowed") or []:
            norm = str(path).replace("\\", "/")
            if ".." in norm or norm.startswith("/") or ":" in norm or norm.startswith("MQL5/") or "/.env" in norm:
                return "FILE_NOT_ALLOWED:" + norm
        if not set(mt.get("allowed_imports") or []) <= (SAFE_IMPORTS | {"unittest"}):
            return "IMPORT_NOT_ALLOWED:" + mt["microtask_id"]
    for mt in kids:
        vec = oracle.load(mt.get("oracle_id") or mission.get("mission_id"))
        if vec is None:
            return "ORACLE_MISSING:" + mt["microtask_id"]
        if vec.get("function") != mt.get("function"):
            return "ORACLE_FUNCTION_MISMATCH:" + mt["microtask_id"]
        untrusted = ((mission.get("factory") or {}).get("admission") == "untrusted-confined")
        if untrusted or vec.get("mac"):
            from .mission_factory import _oracle_mac
            if not vec.get("mac") or vec.get("mac") != _oracle_mac(vec):
                return "ORACLE_NOT_AUTHENTICATED:" + mt["microtask_id"]
            if vec.get("tests_sha256") and vec.get("tests_sha256") != common.sha256_text(mt.get("acceptance_tests") or ""):
                return "ORACLE_TESTS_MISMATCH:" + mt["microtask_id"]
        if untrusted or vec.get("mac"):
            from .mission_factory import oracle_issuer_admitted
            if not oracle_issuer_admitted(vec):
                return "ORACLE_ISSUER_NOT_ADMITTED:" + mt["microtask_id"]
            if mt.get("contract_sha256") and vec.get("contract_sha256") != mt.get("contract_sha256"):
                return "ORACLE_CONTRACT_MISMATCH:" + mt["microtask_id"]
        elif mt.get("contract_sha256") and vec.get("contract_sha256") not in (None, mt.get("contract_sha256")):
            return "ORACLE_CONTRACT_MISMATCH:" + mt["microtask_id"]
    return None


def run_mission():
    q = queue()
    running_before = {r["task_id"] for r in q.list_by_state("RUNNING")}
    rec, token = integrity.acquire(q)
    if rec is None:
        return {"task_id": None, "outcome": "NOT_CLAIMED", "reason": token}
    task_id = rec["task_id"]
    _CTX["last_task_id"] = task_id
    cp = Checkpoint(task_id)
    was_running = task_id in running_before
    _CTX.update(task_id=task_id, token=token)
    try:
        params = rec.get("action_params") or {}
        mission = load_catalog().get(params.get("mission_id")) if rec.get("action") == "minimum_loop" else None
        try:
            integrity.admit(rec, token=token, mission=mission, stop_requested=common.stop_requested())
        except integrity.AdmissionRefused as e:
            _event(event="ADMISSION_REFUSED", task=task_id, reason=e.reason)
            if e.reason == "STOP_PRESENT":
                raise common.Stopped("admission")
            q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "ADMISSION_REFUSED", "reason": e.reason})
            return {"task_id": task_id, "outcome": "ADMISSION_REFUSED", "reason": e.reason}
        # DA01: a mission approved by the Jarvis operator identity must sit inside an active, untampered owner delegation
        did = params.get("delegation_id")
        if did or str(params.get("approved_by", "")).startswith("jarvis-operator:"):
            try:
                drec = delegation.load(did)
                if params.get("approved_by") != drec["operator"]:
                    raise delegation.DelegationError("APPROVER_NOT_THE_DELEGATED_OPERATOR")
                why = delegation.perimeter_check(drec, mission)
                if not why:
                    from .delegated_planner import child_perimeter
                    why = child_perimeter(drec, mission)
                if why:
                    raise delegation.DelegationError(why)
            except delegation.DelegationError as e:
                _event(event="DELEGATION_REFUSED", task=task_id, reason=e.reason)
                if did and delegation.ID_RE.fullmatch(str(did)):
                    delegation.activity(did, "MISSION_REFUSED", {"task_id": task_id, "reason": e.reason})
                q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "AWAITING_AUTHORIZATION", "reason": e.reason})
                return {"task_id": task_id, "outcome": "AWAITING_AUTHORIZATION", "reason": e.reason}
            _CTX["delegation_id"] = did
            delegation.activity(did, "MISSION_STARTED", {"task_id": task_id, "mission_id": mission["mission_id"]})
        # FCC01: Capability Registry + trading action gate + deterministic worker, after the fail-closed admission
        try:
            capres = step(cp, "01b_capabilities", lambda: dict(trading=capabilities.trading_action_check(mission),
                                                               resolution=capabilities.resolve(mission, rec["manifest"]) if mission.get("microtasks") else None))
        except capabilities.CapabilityRefused as e:
            _event(event="ADMISSION_REFUSED", task=task_id, reason=e.reason, detail=e.detail)
            q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "ADMISSION_REFUSED", "reason": e.reason})
            return {"task_id": task_id, "outcome": "ADMISSION_REFUSED", "reason": e.reason}
        if _CTX.get("delegation_id") and mission.get("microtasks") and "team_exchange" in drec["tools"]:
            _form_team(q, task_id, token)          # DA01: a team only when the delegation grants team_exchange
        if mission.get("deterministic"):
            try:
                res = step(cp, "07_deterministic", lambda: capabilities.run_deterministic(mission["deterministic"]))
            except capabilities.CapabilityRefused as e:
                res = {"success": False, "errors": [e.reason]}
            outcome = "VERIFIED_DETERMINISTIC" if res.get("success") else "DETERMINISTIC_FAILED"
            q.transition(task_id, "COMPLETED" if res.get("success") else "BLOCKED", _claim_token=token,
                         minimum_result={"outcome": outcome, "reason": None if res.get("success") else "; ".join(map(str, res.get("errors") or []))[:200]})
            q.release_claim(task_id, token)
            return {"task_id": task_id, "outcome": outcome}
        if was_running:
            cp.data["resumes"] = cp.data.get("resumes", 0) + 1
            cp.save()
            _event(event="RESUME", task=task_id, resumes=cp.data["resumes"])
        t0 = time.time()
        step(cp, "01_receive", lambda: {"task_id": task_id, "action": rec.get("action"), "params": params, "loop": LOOP_VERSION,
                                        "route": _route(rec)})
        if rec.get("action") == "goal_intake":
            res = step(cp, "goal_plan", lambda: _goal_plan(params))
            q.transition(task_id, "COMPLETED", _claim_token=token, minimum_result={"outcome": "PLAN_PROPOSAL_ONLY", **res})
            return {"task_id": task_id, "outcome": "PLAN_PROPOSAL_ONLY"}
        consume = _consume_admission(mission)
        if consume:
            _event(event="ADMISSION_REFUSED", task=task_id, reason=consume)
            q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "ADMISSION_REFUSED", "reason": consume})
            return {"task_id": task_id, "outcome": "ADMISSION_REFUSED", "reason": consume}
        step(cp, "03_decompose", lambda: [mt["microtask_id"] for mt in mission["microtasks"]])
        order = _dependency_order(mission["microtasks"])
        deps = cp.data["state"].setdefault("dependency_receipts", {})
        final, mt, commit = None, order[0], None
        child_results = []
        for mt in order:
            blocked = [d for d in (mt.get("depends_on") or []) if not _dependency_verified(cp, mission, d, deps.get(d))]
            if blocked:
                final = {"outcome": "QUARANTINE", "reason": "DEPENDENCY_FAILED:" + ",".join(blocked), "microtask_id": mt["microtask_id"]}
                child_results.append(final)
                deps[mt["microtask_id"]] = {"outcome": "BLOCKED", "reason": final["reason"]}
                break
            _activate_child_state(cp, mt["microtask_id"])
            final = step(cp, _child_step(mission, mt, "07_11_execute_review"), lambda mt=mt: run_microtask(cp, mission, mt))
            if final["outcome"] == "INTEGRATE":
                try:
                    issue_receipt(cp, mission, mt, final, token)
                    integ = integrate(cp, mission, mt, final, token)
                except receipts.ReceiptRejected as e:
                    integ = {"refused": "RECEIPT_" + e.reason}
                if integ.get("refused"):
                    final = dict(final, outcome="QUARANTINE", reason="INTEGRATION_" + integ["refused"])
                    quarantine(cp, mission, final)
                elif integ.get("training_verified"):
                    final = dict(final, outcome="VERIFIED_TRAINING")
                commit = (integ or {}).get("commit") or commit
            else:
                quarantine(cp, mission, final)
            receipt = cp.get(_child_step(mission, mt, "11b_receipt"))
            persisted = _persisted_artifact_bytes(mission, mt)
            code_now = persisted if persisted is not None else (cp.data["state"].get("code") or "")
            deps[mt["microtask_id"]] = {"outcome": final["outcome"], "reason": final.get("reason"),
                                        "receipt_mac": (receipt or {}).get("mac"), "commit": commit,
                                        "code_sha256": common.sha256_text(code_now),
                                        "attempt": cp.data["state"].get("attempt"),
                                        "claim_token_sha256": receipts.digest(token.encode()) if token else (receipt or {}).get("claim_token_sha256"),
                                        "contract_sha256": mt.get("contract_sha256")}
            child_results.append(dict(final, microtask_id=mt["microtask_id"]))
            cp.data["state"]["dependency_receipts"] = deps
            buckets = cp.data["state"].setdefault("child_buckets", {})
            buckets[mt["microtask_id"]] = {k: v for k, v in cp.data["state"].items() if k not in _CHILD_KEEP and k != "active_child"}
            cp.save()
            if final["outcome"] not in ("INTEGRATE", "VERIFIED_TRAINING"):
                break
        if child_results and all(r["outcome"] in ("INTEGRATE", "VERIFIED_TRAINING") for r in child_results) and len(child_results) == len(order):
            final = dict(child_results[-1], outcome=child_results[-1]["outcome"], children=child_results)
        st = cp.data["state"]
        evidence = step(cp, "10_evidence", lambda: {
            "mission_id": mission["mission_id"], "outcome": final["outcome"], "reason": final.get("reason"),
            "attempts": st.get("attempt"), "review_rounds": st.get("review_round"), "history": st.get("history"),
            "receipt": cp.get(_child_step(mission, mt, "11b_receipt")), "integration": cp.get(_child_step(mission, mt, "12_integrate")),
            "quarantine": cp.get(_child_step(mission, mt, "12_quarantine")), "dependency_receipts": deps, "children": child_results,
            "messages": [{k: r[k] for k in ("seq", "msg_id", "from", "to", "kind", "content_sha256", "in_reply_to", "meta")} for r in messages.for_mission(mission["mission_id"])],
            "wall_s_this_run": round(time.time() - t0, 1), "resumes": cp.data.get("resumes", 0), "premium_calls": 0,
            "native_review": native_review_status(),
            "run_id": "%s:%s" % (mission["mission_id"], st.get("attempt") or 1),
            "attempt": st.get("attempt"), "contract_sha256": mt.get("contract_sha256"),
            "report_path": str(common.state_dir() / "evidence" / (mission["mission_id"] + ".json"))})
        evidence["report_sha256"] = receipts.digest({k: v for k, v in evidence.items() if k != "report_sha256"})
        common.atomic_write_json(common.state_dir() / "evidence" / (mission["mission_id"] + ".json"), evidence)

        def learn():
            digest = receipts.digest(evidence)
            buckets = st.get("child_buckets") or {}
            recorded = child_results or [final]
            for item in recorded:
                child = next((m for m in mission["microtasks"] if m["microtask_id"] == item.get("microtask_id")), mt)
                bucket = buckets.get(child["microtask_id"]) or st
                code = bucket.get("code") or st.get("code") or ""
                d = _digests(mission, child)
                recpt = cp.get(_child_step(mission, child, "11b_receipt")) or {}
                persisted = _persisted_artifact_bytes(mission, child)
                current_code = persisted if persisted is not None else code
                expected = current_receipt_expected(mission, child, current_code, bucket.get("attempt") or st.get("attempt"), _CTX.get("token"))
                prov = dict(source="minimum-loop", sha256=digest, status=item.get("outcome"), revision=mission.get("spec_revision") or 1,
                            microtask_id=child["microtask_id"], function=child.get("function"),
                            code_sha256=common.sha256_text(current_code) if current_code else None, contract_sha256=child.get("contract_sha256"),
                            tests_sha256=d.get("tests_sha256"), oracle_sha256=d.get("oracle_sha256"),
                            spec_sha256=d.get("spec_sha256"), receipt_mac=recpt.get("mac"))
                if knowledge_success_allowed(item, recpt, expected):
                    policy.record_verified(d, code, mission["mission_id"], item["outcome"])
                    knowledge.add_knowledge(mission["mission_id"], "SUCCESS", "%s verificata (%s); autore %s, revisore %s." % (
                        child["function"], item["outcome"], item.get("author"), item.get("reviewer")), mission.get("tags", []),
                        next_eligible=None, **prov)
                elif item.get("outcome") in ("INTEGRATE", "VERIFIED_TRAINING"):
                    knowledge.add_knowledge(mission["mission_id"], "CANDIDATE", "%s verificata senza receipt: non qualificata." % child["function"],
                                            mission.get("tags", []), **dict(prov, status="CHECKED_NOT_QUALIFIED"))
                else:
                    knowledge.add_failure(mission["mission_id"], item.get("reason", "?"), "%s in quarantena: %s." % (child["function"], item.get("reason")), mission.get("tags", []),
                                          **prov)
            return True
        step(cp, "13_learn", learn)
        commit = commit or (cp.get(_child_step(mission, mt, "12_integrate")) or {}).get("commit")
        if final["outcome"] == "INTEGRATE":
            q.transition(task_id, "COMPLETED", _claim_token=token, minimum_result={"outcome": "INTEGRATED", "commit": commit})
        elif final["outcome"] == "VERIFIED_TRAINING":
            q.transition(task_id, "COMPLETED", _claim_token=token, minimum_result={"outcome": "VERIFIED_TRAINING", "commit": None})
        else:
            q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "QUARANTINE", "reason": final.get("reason")})
        q.release_claim(task_id, token)
        return {"task_id": task_id, "outcome": final["outcome"], "reason": final.get("reason"), "commit": commit}
    except common.Stopped as s:
        r = str(s)
        if r.startswith("DELEGATION:") and r != "DELEGATION:STOP_PRESENT":
            # revocation / expiry / tampering during execution: the mission stops here and waits for a new authorization
            _event(event="DELEGATION_HALT", task=task_id, reason=r)
            delegation.activity(_CTX["delegation_id"], "MISSION_HALTED", {"task_id": task_id, "reason": r[11:]})
            q.transition(task_id, "BLOCKED", _claim_token=token, minimum_result={"outcome": "AWAITING_AUTHORIZATION", "reason": r[11:]})
            q.release_claim(task_id, token)
            return {"task_id": task_id, "outcome": "DELEGATION_HALTED", "reason": r[11:]}
        raise
    finally:
        if _CTX.get("team"):
            try:
                _CTX["team"].close()
            except Exception:  # noqa: BLE001
                pass
        _CTX.update(task_id=None, token=None, delegation_id=None, team=None, exchange=None)


def _route(rec):
    """Reuse of the existing Router (orchestrator_v1.core.router): decision recorded, never auto-escalated to premium."""
    try:
        from orchestrator_v1.core import router
        d = router.route(rec)
        return {"tier": d.tier, "executor": d.executor, "reason": d.reason[:200]}
    except Exception as e:  # noqa: BLE001 - the router is advisory here
        return {"tier": "UNAVAILABLE", "reason": "%s:%s" % (type(e).__name__, str(e)[:120])}


def _goal_plan(params):
    prompt = ("Obiettivo del proprietario: %s\n\nScomponi in al massimo 5 microtask concreti. Per ciascuno indica: obiettivo, file probabili, "
              "test di accettazione deterministico. Rispondi in italiano, elenco numerato breve. Non dichiarare nulla come eseguito.") % params.get("text", "")
    res = agents.infer("agent-a", prompt, num_predict=500)
    msg = messages.post(params["mission_id"], "agent-a", "jarvis", "PLAN_PROPOSAL", res.get("response_text") or res.get("error") or "", meta={"model": res.get("model")})
    return {"plan_msg_id": msg["msg_id"], "plan": (res.get("response_text") or "")[:3000], "error": res.get("error"),
            "executable": False, "why": "nessun test di accettazione deterministico approvato per questo obiettivo: serve una specifica prima dell'esecuzione"}


def requeue(task_id, note="", approver="owner-directive:MINIMUM-AUTONOMY-02"):
    """Owner/Jarvis decision to retry a quarantined mission: the old checkpoint is ARCHIVED (never deleted)."""
    q = queue()
    rec = q.get(task_id)
    if rec["state"] == "RUNNING" and (common.state_dir() / "loop.lock").exists():
        raise ValueError("LOOP_RUNNING")
    if rec["state"] not in ("BLOCKED", "FAILED", "RUNNING"):
        raise ValueError("NOT_RETRYABLE_" + rec["state"])
    d = common.state_dir() / "missions" / task_id
    if d.exists():
        n = len(list(d.parent.glob(task_id + ".run*"))) + 1
        d.rename(d.parent / ("%s.run%d" % (task_id, n)))
    prev = rec.get("minimum_result")
    params = dict(rec.get("action_params") or {})
    if rec.get("action") == "minimum_loop":
        m = load_catalog()[params["mission_id"]]
        params.update(approved_by=approver, approved_digest=integrity.approval_digest(rec["manifest"], m), approved_at=common.now_iso())
    q.transition(task_id, "QUEUED", action_params=params, minimum_result=None, dispatch_claim=None, requeued_at=common.now_iso(), requeue_note=note, previous_results=(rec.get("previous_results") or []) + [prev])
    _event(event="REQUEUE", task=task_id, note=note, previous=prev)
    return {"task_id": task_id, "state": "QUEUED", "archived_previous": prev}


class LoopLock:
    def __init__(self):
        self.path = common.state_dir() / "loop.lock"

    def __enter__(self):
        if self.path.exists():
            info = common.read_json(self.path, {})
            pid = info.get("pid")
            alive = False
            if pid:
                r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True) if os.name == "nt" else None
                alive = bool(r and str(pid) in r.stdout)
            if alive:
                raise RuntimeError("LOOP_ALREADY_RUNNING pid=%s" % pid)
            _event(event="STALE_LOCK_REMOVED", pid=pid)
            self.path.unlink()
        fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, json.dumps({"pid": os.getpid(), "at": common.now_iso()}).encode())
        os.close(fd)
        return self

    def __exit__(self, *a):
        self.path.unlink(missing_ok=True)


def run(max_missions=1, delegation_id=None):
    agents.register_identities()
    results = []
    with LoopLock():
        _event(event="LOOP_START", version=LOOP_VERSION, pid=os.getpid())
        _event(event="SANDBOX_RECOVERY", results=confine.recover_leftovers())
        common.atomic_write_json(common.state_dir() / "loop_status.json", {"running": True, "pid": os.getpid(), "since": common.now_iso()})
        try:
            while len(results) < max_missions:
                if common.stop_requested():
                    _event(event="STOP_HONOURED")
                    break
                common.atomic_write_json(common.state_dir() / "loop_status.json", {"running": True, "pid": os.getpid(), "since": common.now_iso()})
                if delegation_id:
                    from . import delegated_planner
                    try:
                        _event(event="DELEGATED_PLAN", **{"delegation": delegation_id, **delegated_planner.plan(delegation_id)})
                    except delegation.DelegationError as e:
                        _event(event="DELEGATION_CANNOT_ACT", delegation=delegation_id, reason=e.reason)
                        break
                try:
                    r = run_mission()
                except AssertionError as e:            # lost/expired claim or refused transition: stop, never continue blindly
                    import traceback
                    _event(event="LOOP_ABORTED_FENCING", task=_CTX.get("last_task_id"), error=str(e)[:300], tb=traceback.format_exc()[-1500:])
                    results.append({"task_id": _CTX.get("last_task_id"), "outcome": "ABORTED", "reason": str(e)[:200]})
                    break
                except common.Stopped as s:
                    _event(event="STOP_HONOURED", task=_CTX.get("last_task_id"), at_step=str(s))
                    results.append({"task_id": _CTX.get("last_task_id"), "outcome": "STOPPED"})
                    break
                if r.get("outcome") == "NOT_CLAIMED":
                    _event(event="NOTHING_TO_CLAIM", reason=r.get("reason"))
                    break
                results.append(r)
                _event(event="MISSION_DONE", **r)
                if delegation_id and r.get("task_id"):
                    rr = queue().get(r["task_id"])
                    if (rr.get("action_params") or {}).get("delegation_id") == delegation_id:
                        delegation.activity(delegation_id, "MISSION_DONE", {k: r.get(k) for k in ("task_id", "outcome", "reason", "commit")})
                if r.get("outcome") == "DELEGATION_HALTED":
                    break
        finally:
            common.atomic_write_json(common.state_dir() / "loop_status.json", {"running": False, "last_results": results, "until": common.now_iso()})
            _event(event="LOOP_END", results=results)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jarvis_v1.minimum.loop")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    r = sub.add_parser("run")
    r.add_argument("--max", type=int, default=1)
    r.add_argument("--delegation", default=None)
    rq = sub.add_parser("requeue")
    rq.add_argument("task_id")
    rq.add_argument("--note", default="")
    sub.add_parser("status")
    sub.add_parser("verify-messages")
    a = ap.parse_args(argv)
    if a.cmd == "seed":
        print(json.dumps(seed()))
    elif a.cmd == "run":
        print(json.dumps(run(a.max, delegation_id=a.delegation), ensure_ascii=False, indent=1))
    elif a.cmd == "requeue":
        print(json.dumps(requeue(a.task_id, a.note)))
    elif a.cmd == "status":
        q = queue()
        print(json.dumps([{"task_id": r["task_id"], "state": r["state"], "result": r.get("minimum_result")} for r in q.list_all()], ensure_ascii=False, indent=1))
    elif a.cmd == "verify-messages":
        print(json.dumps(messages.verify_chain()))


if __name__ == "__main__":
    main()

"""Minimum Autonomous Development Loop (MINIMUM-AUTONOMY-01).

goal -> knowledge -> microtasks -> executable spec -> capability selection -> assignment -> isolated execution ->
deterministic tests -> error-guided correction -> evidence -> review by a DIFFERENT agent -> integration into the
authorized candidate branch or quarantine -> Knowledge/Failure Memory -> next eligible mission.

Missions live in the existing orchestrator_v1 TaskQueue. Every step is checkpointed (atomic JSON) so an interrupted
run resumes without repeating effects. Only localhost services are contacted (Ollama); premium calls: none by design.
"""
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

from . import agents, common, confine, knowledge, messages

LOOP_VERSION = "minimum-loop 1.0.0"
CATALOG_DIR = common.PACKAGE_DIR / "missions"
GENERATED_DIR = common.PACKAGE_DIR / "generated"
CRASH_AFTER = os.environ.get("NEXUS_MIN_CRASH_AFTER", "")


def queue():
    return TaskQueue(str(common.state_dir() / "task_queue.json"))


def task_id_for(mission_id):
    return "TASK_" + mission_id.replace("-", "_")


def manifest_for(m, approval="AUTO", created_by="owner-directive:MINIMUM-AUTONOMY-01"):
    t = m["microtasks"][0] if m.get("microtasks") else {}
    return {"task_id": task_id_for(m["mission_id"]), "title": m["title"][:200], "objective": m["goal"][:2000],
            "task_type": "CODE" if t else "RESEARCH", "priority": "NORMAL", "risk_level": "A1",
            "scientific_risk": "NONE", "code_risk": "LOW" if t else "NONE", "financial_risk": "NONE",
            "required_capabilities": ["local_code_generation", "local_review", "confined_tests"] if t else ["local_planning"],
            "deterministic_tools_available": True, "repo_scope": "NEXUS_MINIMUM_AUTONOMY_01/candidate",
            "files_allowed": t.get("files_allowed", []), "files_forbidden": ["**/.env", "MQL5/**", "server/trading_v1/**"],
            "dependencies": [], "blockers": [], "expected_artifacts": t.get("files_allowed") or ["plan proposal"],
            "success_criteria": ["acceptance tests pass in AppContainer", "independent local review APPROVE"] if t else ["plan proposal recorded"],
            "verifier": "jarvis_v1.minimum.confine.run_tests", "estimated_complexity": "SMALL", "estimated_runtime": "15m",
            "premium_allowed": False, "preferred_executor": "TIER1_LOCAL_CHEAP", "fallback_executors": ["TIER2_LOCAL_STRONG"],
            "approval_required": approval, "created_by": created_by, "created_at": common.now_iso(),
            "tenant_id": "max", "account_scope_id": None}


def load_catalog():
    out = {}
    for f in sorted(glob.glob(str(CATALOG_DIR / "MA-*.json"))):
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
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
        q.submit(manifest_for(m), action="minimum_loop", action_params={"mission_id": mid, "approved_by": approved_by})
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


def step(cp, name, fn):
    if cp.done(name):
        return cp.get(name)
    if common.stop_requested():
        raise common.Stopped(name)
    t0 = time.monotonic()
    result = fn()
    cp.mark(name, result, common.monotonic_ms(t0))
    return result


def _event(**kw):
    kw["at"] = common.now_iso()
    common.append_jsonl(common.state_dir() / "loop_events.jsonl", kw)


def _git(*args, timeout=120):
    r = subprocess.run(["git", "-C", str(common.CANDIDATE_ROOT), "-c", "user.name=NEXUS Jarvis Loop",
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


def run_microtask(cp, mission, mt):
    mid = mission["mission_id"]
    st = cp.data["state"]

    lessons = step(cp, "02_knowledge", lambda: [x["text"] for x in knowledge.retrieve(mission["goal"] + " " + mt["function"], mission.get("tags", []))])
    spec = step(cp, "04_spec", lambda: {k: mt[k] for k in ("microtask_id", "objective", "module", "function", "baseline", "files_allowed",
                                                            "inputs_outputs", "contract", "allowed_imports", "forbidden", "budget", "escalation", "rollback")}
                | {"acceptance_tests_sha256": common.sha256_text(mt["acceptance_tests"])})

    def select():
        ident = agents.IDENTITIES["agent-a"]
        rev = agents.IDENTITIES["agent-b"]
        return {"deterministic_generator": None, "reason": "nessun generatore deterministico per questa funzione: serve un modello locale",
                "implementer": {"agent": "agent-a", "model": ident["model"], "fallback": ident["fallback_models"]},
                "reviewer": {"agent": "agent-b", "model": rev["model"]}, "verifier": "confine.run_tests (AppContainer)",
                "premium": "non ammesso (premium_allowed=false)"}
    sel = step(cp, "05_select", select)
    step(cp, "06_assign", lambda: messages.post(mid, "jarvis", "agent-a", "ASSIGN",
                                                json.dumps({"spec": spec, "lessons": lessons}, ensure_ascii=False))["msg_id"])

    budget = mt["budget"]
    st.setdefault("attempt", 0)
    st.setdefault("review_round", 0)
    st.setdefault("history", [])
    cp.save()
    deadline = time.time() + budget["wall_budget_s"]
    previous = st.get("previous")
    impl_msg_id = st.get("impl_msg_id")
    final = None
    while True:
        if common.stop_requested():
            raise common.Stopped("before_attempt")
        if time.time() > deadline:
            final = {"outcome": "QUARANTINE", "reason": "WALL_BUDGET_EXCEEDED"}
            break
        # ---- 7. implementation (Agent A) unless the last attempt's result is already persisted
        if st.get("phase") in (None, "IMPLEMENT"):
            if st["attempt"] >= budget["implementation_attempts"]:
                final = {"outcome": "QUARANTINE", "reason": "ATTEMPTS_EXHAUSTED"}
                break
            model = sel["implementer"]["model"] if st["attempt"] < 2 else sel["implementer"]["fallback"][0]
            repeat = bool(previous) and len([h for h in st["history"] if h.get("code_sha256") == common.sha256_text(previous.get("code", ""))]) >= 1
            res = agents.infer("agent-a", agents.implementer_prompt(spec, lessons, previous, tests=mt["acceptance_tests"]), model=model,
                               timeout=budget["inference_timeout_s"], temperature=0.7 if repeat else 0.2)
            if _resource_wait(st, res, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            st["attempt"] += 1
            if not res.get("success"):
                st["history"].append({"attempt": st["attempt"], "model": model, "inference_error": res.get("error")})
                knowledge.add_failure(mid, "INFERENCE:" + str(res.get("error"))[:80], "Inferenza fallita con %s: %s" % (model, res.get("error")), ["inference", model])
                cp.save()
                continue
            code = agents.extract_code(res["response_text"])
            parent = [st["last_review_msg_id"]] if st.get("last_review_msg_id") else []
            m = messages.post(mid, "agent-a", "jarvis", "IMPLEMENTATION", code, in_reply_to=parent + ([impl_msg_id] if impl_msg_id else []),
                              meta={"model": model, "attempt": st["attempt"], "prompt_sha256": res["prompt_sha256"],
                                    "wall_s": res.get("wall_seconds"), "eval_count": res.get("eval_count")})
            impl_msg_id = st["impl_msg_id"] = m["msg_id"]
            st["code"] = code
            st["phase"] = "TEST"
            cp.save()
        # ---- 8. deterministic verification: static policy + confined tests
        if st["phase"] == "TEST":
            code = st["code"]
            violations = confine.static_policy(code, spec["allowed_imports"])
            if violations:
                tr = {"executed": False, "passed": False, "refused": "STATIC_POLICY", "violations": violations}
            else:
                tr = confine.run_tests(spec["module"], code, mt["acceptance_tests"], timeout_s=budget["test_timeout_s"])
            test_text = json.dumps({k: tr.get(k) for k in ("passed", "refused", "violations", "summary", "exit_code", "timed_out")}, ensure_ascii=False)
            tm = messages.post(mid, "verifier", "jarvis", "TEST_RESULT", test_text, in_reply_to=[impl_msg_id],
                               meta={"code_sha256": common.sha256_text(code), "seconds": tr.get("seconds")})
            st["history"].append({"attempt": st["attempt"], "author": (messages.get(impl_msg_id) or {}).get("from"), "code_sha256": common.sha256_text(code), "tests_passed": tr.get("passed"),
                                  "refused": tr.get("refused"), "violations": tr.get("violations"), "summary": tr.get("summary"),
                                  "test_msg_id": tm["msg_id"]})
            st["last_test"] = tr
            if tr.get("refused") == "CONFINEMENT_NOT_QUALIFIED":
                final = {"outcome": "QUARANTINE", "reason": "CONFINEMENT_NOT_QUALIFIED"}
                break
            if not tr.get("passed"):
                details = (tr.get("summary") or {}).get("details") or []
                out = agents.compact_failures(details) or json.dumps(tr.get("violations") or tr.get("stderr_tail"))[:1500]
                sig = (out.strip().splitlines() or ["?"])[-1][:160]
                knowledge.add_failure(mid, sig, "%s: caso fallito '%s' (tentativo %d)." % (spec["function"], sig, st["attempt"]), mission.get("tags", []))
                previous = st["previous"] = {"code": code, "test_output": out}
                st["phase"] = "DIAGNOSE" if st["attempt"] < budget["implementation_attempts"] else "IMPLEMENT"
                cp.save()
                continue
            st["phase"] = "REVIEW"
            cp.save()
        # ---- 9. error-guided correction: Agent B diagnoses A's failing code and proposes a corrected version (a PATCH
        #         authored by agent-b). The patch is verified by the same confined tests and then reviewed by agent-a,
        #         so the final approver is never the author of the code under review.
        if st["phase"] == "DIAGNOSE":
            impl = messages.get(impl_msg_id)
            dprompt = agents.patch_prompt(spec, impl, previous["test_output"], mt["acceptance_tests"])
            dres = agents.infer("agent-b", dprompt, timeout=budget["inference_timeout_s"], num_predict=900)
            if _resource_wait(st, dres, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            analysis, patch, cid = agents.split_patch(dres.get("response_text")) if dres.get("success") else ("", "", "")
            causal = cid == impl["content_sha256"][:8]
            dm = messages.post(mid, "agent-b", "agent-a", "DIAGNOSIS", analysis or (dres.get("error") or "")[:600],
                               in_reply_to=[impl_msg_id, st["history"][-1].get("test_msg_id")],
                               meta={"model": agents.IDENTITIES["agent-b"]["model"], "prompt_sha256": dres.get("prompt_sha256"),
                                     "reviewed_content_sha256": impl["content_sha256"], "hash_cited_correctly": causal, "wall_s": dres.get("wall_seconds"),
                                     "prompt_embeds_impl": agents.numbered(impl["content"]) in dprompt, "patch_proposed": bool(patch)})
            st["last_review_msg_id"] = dm["msg_id"]
            usable = bool(patch) and common.sha256_text(patch) != impl["content_sha256"] and st["attempt"] < budget["implementation_attempts"]
            st["history"].append({"diagnosis_msg_id": dm["msg_id"], "issues": analysis.count("\n") + 1 if analysis else 0, "hash_cited": causal,
                                  "patch_proposed": bool(patch), "patch_used": usable, "reviewer_error": dres.get("error")})
            if usable:
                st["attempt"] += 1
                pm = messages.post(mid, "agent-b", "jarvis", "IMPLEMENTATION", patch, in_reply_to=[dm["msg_id"], impl_msg_id],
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
            rres = agents.infer(reviewer, rprompt, json_mode=True, timeout=budget["inference_timeout_s"], num_predict=700)
            if _resource_wait(st, rres, mid, cp):
                final = st.get("resource_final")
                if final:
                    break
                continue
            review = agents.parse_review(rres.get("response_text")) if rres.get("success") else None
            causal = bool(review) and review["code_id"] == impl["content_sha256"][:8]
            rm = messages.post(mid, reviewer, impl["from"], "REVIEW", json.dumps(review or {"unparsed": (rres.get("response_text") or rres.get("error") or "")[:600]}, ensure_ascii=False),
                               in_reply_to=[impl_msg_id], meta={"model": agents.IDENTITIES[reviewer]["model"], "prompt_sha256": rres.get("prompt_sha256"),
                                                                "reviewed_content_sha256": impl["content_sha256"], "hash_cited_correctly": causal,
                                                                "wall_s": rres.get("wall_seconds"), "prompt_embeds_impl": agents.numbered(impl["content"]) in rprompt})
            st["last_review_msg_id"] = rm["msg_id"]
            st["review_round"] += 1
            st["history"].append({"review_round": st["review_round"], "review_msg_id": rm["msg_id"], "reviewer": reviewer, "author": impl["from"], "verdict": (review or {}).get("verdict"),
                                  "issues": len((review or {}).get("issues", [])), "hash_cited": causal, "reviewer_error": rres.get("error")})
            if rm["from"] == impl["from"]:
                final = {"outcome": "QUARANTINE", "reason": "SELF_APPROVAL_REFUSED"}
                break
            # Approval = verdict APPROVE from a different identity on tests that passed. The code_id echo is a comprehension
            # metric (recorded); the causal dependency itself is proven by the recomputable prompt hash over A's message.
            if review and review["verdict"] == "APPROVE":
                final = {"outcome": "INTEGRATE", "impl_msg_id": impl_msg_id, "review_msg_id": rm["msg_id"], "author": impl["from"], "reviewer": reviewer}
                break
            if st["review_round"] >= budget["review_rounds"] or st["attempt"] >= budget["implementation_attempts"]:
                final = {"outcome": "QUARANTINE", "reason": "REVIEW_NOT_APPROVED" if review else "REVIEW_UNPARSEABLE",
                         "impl_msg_id": impl_msg_id, "review_msg_id": rm["msg_id"]}
                break
            previous = st["previous"] = {"code": impl["content"], "review": review or {"note": "revisione non interpretabile: ricontrolla la specifica"},
                                         "review_msg_id": rm["msg_id"]}
            st["phase"] = "IMPLEMENT"
            cp.save()
            continue
    st["final"] = final
    cp.save()
    return final


def integrate(cp, mission, mt, final):
    mid = mission["mission_id"]
    code = cp.data["state"]["code"]
    target = GENERATED_DIR / (mt["module"] + ".py")
    ttarget = GENERATED_DIR / "tests" / ("test_" + mt["module"] + ".py")
    marker = "[%s]" % mt["microtask_id"]

    def do():
        rc, log = _git("log", "--oneline", "-50", "--grep", marker, "--fixed-strings")
        if rc == 0 and log.strip():
            return {"commit": log.split()[0], "idempotent_skip": True}
        recheck = confine.run_tests(mt["module"], code, mt["acceptance_tests"])
        if not recheck.get("passed"):
            return {"refused": "RECHECK_FAILED", "summary": recheck.get("summary")}
        (GENERATED_DIR / "tests").mkdir(parents=True, exist_ok=True)
        for p, header in ((GENERATED_DIR / "__init__.py", '"""Code produced by the local workforce (MINIMUM-AUTONOMY-01). Each file: one mission commit."""\n'),
                          (GENERATED_DIR / "tests" / "__init__.py", "")):
            if not p.exists():
                p.write_text(header, encoding="utf-8")
        head = ('"""%s — written by %s (code sha %s), reviewed by %s, tests passed in AppContainer.\n'
                'Mission %s, impl %s, review %s. Do not edit by hand: re-run the mission."""\n') % (
            mission["title"], final.get("author", "agent-a"), common.sha256_text(code)[:12], final.get("reviewer", "agent-b"), mid, final["impl_msg_id"], final["review_msg_id"])
        target.write_text(head + code, encoding="utf-8")
        tests = mt["acceptance_tests"].replace("from %s import" % mt["module"], "from jarvis_v1.minimum.generated.%s import" % mt["module"]).replace(
            "\nfrom %s import" % mt["module"], "\nfrom jarvis_v1.minimum.generated.%s import" % mt["module"])
        ttarget.write_text(tests, encoding="utf-8")
        rels = [str(p.relative_to(common.CANDIDATE_ROOT)).replace("\\", "/") for p in
                (target, ttarget, GENERATED_DIR / "__init__.py", GENERATED_DIR / "tests" / "__init__.py")]
        rc, log = _git("add", "--", *rels)
        if rc != 0:
            return {"refused": "GIT_ADD", "log": log[-400:]}
        msg = "%s %s %s\n\nLocal workforce mission. Author %s, reviewer %s, verifier AppContainer tests.\nimpl=%s review=%s premium_calls=0" % (
            mid, mission["title"], marker, final.get("author", "agent-a"), final.get("reviewer", "agent-b"), final["impl_msg_id"], final["review_msg_id"])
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
        return {"commit": sha.strip(), "files": rels}
    return step(cp, "12_integrate", do)


def quarantine(cp, mission, final):
    def do():
        qdir = common.state_dir() / "quarantine" / mission["mission_id"]
        qdir.mkdir(parents=True, exist_ok=True)
        (qdir / "last_code.py").write_text(cp.data["state"].get("code") or "", encoding="utf-8")
        common.atomic_write_json(qdir / "reason.json", final)
        return {"quarantine_dir": str(qdir)}
    return step(cp, "12_quarantine", do)


def run_mission(task_id):
    q = queue()
    rec = q.get(task_id)
    cp = Checkpoint(task_id)
    if rec["state"] == "RUNNING":
        cp.data["resumes"] = cp.data.get("resumes", 0) + 1
        cp.save()
        _event(event="RESUME", task=task_id, resumes=cp.data["resumes"])
    else:
        q.transition(task_id, "RUNNING", executor="jarvis-minimum-loop")
    params = rec.get("action_params") or {}
    t0 = time.time()
    step(cp, "01_receive", lambda: {"task_id": task_id, "action": rec.get("action"), "params": params, "loop": LOOP_VERSION})
    if rec.get("action") == "goal_intake":
        res = step(cp, "goal_plan", lambda: _goal_plan(params))
        q.transition(task_id, "COMPLETED", result_packet=None, minimum_result={"outcome": "PLAN_PROPOSAL_ONLY", **res})
        return {"task_id": task_id, "outcome": "PLAN_PROPOSAL_ONLY"}
    mission = load_catalog()[params["mission_id"]]
    step(cp, "03_decompose", lambda: [mt["microtask_id"] for mt in mission["microtasks"]])
    mt = mission["microtasks"][0]
    final = step(cp, "07_11_execute_review", lambda: run_microtask(cp, mission, mt))
    if final["outcome"] == "INTEGRATE":
        integ = integrate(cp, mission, mt, final)
        if integ.get("refused"):
            final = dict(final, outcome="QUARANTINE", reason="INTEGRATION_" + integ["refused"])
            quarantine(cp, mission, final)
    else:
        quarantine(cp, mission, final)
    st = cp.data["state"]
    infs = [h for h in st.get("history", []) if "attempt" in h and ("code_sha256" in h or "inference_error" in h)]
    evidence = step(cp, "10_evidence", lambda: {
        "mission_id": mission["mission_id"], "outcome": final["outcome"], "reason": final.get("reason"),
        "attempts": st.get("attempt"), "review_rounds": st.get("review_round"), "history": st.get("history"),
        "integration": cp.get("12_integrate"), "quarantine": cp.get("12_quarantine"),
        "messages": [{k: r[k] for k in ("seq", "msg_id", "from", "to", "kind", "content_sha256", "in_reply_to", "meta")} for r in messages.for_mission(mission["mission_id"])],
        "wall_s_this_run": round(time.time() - t0, 1), "resumes": cp.data.get("resumes", 0), "premium_calls": 0})
    common.atomic_write_json(common.state_dir() / "evidence" / (mission["mission_id"] + ".json"), evidence)

    def learn():
        if final["outcome"] == "INTEGRATE":
            knowledge.add_knowledge(mission["mission_id"], "SUCCESS", "%s integrata dopo %d tentativi e %d revisioni; modello %s." % (
                mt["function"], st.get("attempt"), st.get("review_round"), agents.IDENTITIES["agent-a"]["model"]), mission.get("tags", []))
        else:
            knowledge.add_failure(mission["mission_id"], final.get("reason", "?"), "%s in quarantena: %s." % (mt["function"], final.get("reason")), mission.get("tags", []))
        return True
    step(cp, "13_learn", learn)
    if final["outcome"] == "INTEGRATE":
        q.transition(task_id, "COMPLETED", minimum_result={"outcome": "INTEGRATED", "commit": (cp.get("12_integrate") or {}).get("commit")})
    else:
        q.transition(task_id, "BLOCKED", minimum_result={"outcome": "QUARANTINE", "reason": final.get("reason")})
    return {"task_id": task_id, "outcome": final["outcome"], "reason": final.get("reason"), "commit": (cp.get("12_integrate") or {}).get("commit")}


def _goal_plan(params):
    prompt = ("Obiettivo del proprietario: %s\n\nScomponi in al massimo 5 microtask concreti. Per ciascuno indica: obiettivo, file probabili, "
              "test di accettazione deterministico. Rispondi in italiano, elenco numerato breve. Non dichiarare nulla come eseguito.") % params.get("text", "")
    res = agents.infer("agent-a", prompt, num_predict=500)
    msg = messages.post(params["mission_id"], "agent-a", "jarvis", "PLAN_PROPOSAL", res.get("response_text") or res.get("error") or "", meta={"model": res.get("model")})
    return {"plan_msg_id": msg["msg_id"], "plan": (res.get("response_text") or "")[:3000], "error": res.get("error"),
            "executable": False, "why": "nessun test di accettazione deterministico approvato per questo obiettivo: serve una specifica prima dell'esecuzione"}


def requeue(task_id, note=""):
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
    q.transition(task_id, "QUEUED", minimum_result=None, requeued_at=common.now_iso(), requeue_note=note, previous_results=(rec.get("previous_results") or []) + [prev])
    _event(event="REQUEUE", task=task_id, note=note, previous=prev)
    return {"task_id": task_id, "state": "QUEUED", "archived_previous": prev}


def next_eligible():
    q = queue()
    running = q.list_by_state("RUNNING")
    if running:
        return running[0]["task_id"]
    queued = [r for r in q.list_by_state("QUEUED") if r.get("action") in ("minimum_loop", "goal_intake")]
    queued.sort(key=lambda r: (r.get("action") != "goal_intake", r["created_at"]))
    return queued[0]["task_id"] if queued else None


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


def run(max_missions=1):
    agents.register_identities()
    results = []
    with LoopLock():
        _event(event="LOOP_START", version=LOOP_VERSION, pid=os.getpid())
        common.atomic_write_json(common.state_dir() / "loop_status.json", {"running": True, "pid": os.getpid(), "since": common.now_iso()})
        try:
            while len(results) < max_missions:
                if common.stop_requested():
                    _event(event="STOP_HONOURED")
                    break
                tid = next_eligible()
                if not tid:
                    break
                common.atomic_write_json(common.state_dir() / "loop_status.json", {"running": True, "pid": os.getpid(), "current": tid, "since": common.now_iso()})
                try:
                    r = run_mission(tid)
                except common.Stopped as s:
                    _event(event="STOP_HONOURED", task=tid, at_step=str(s))
                    results.append({"task_id": tid, "outcome": "STOPPED"})
                    break
                results.append(r)
                _event(event="MISSION_DONE", **r)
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
    rq = sub.add_parser("requeue")
    rq.add_argument("task_id")
    rq.add_argument("--note", default="")
    sub.add_parser("status")
    sub.add_parser("verify-messages")
    a = ap.parse_args(argv)
    if a.cmd == "seed":
        print(json.dumps(seed()))
    elif a.cmd == "run":
        print(json.dumps(run(a.max), ensure_ascii=False, indent=1))
    elif a.cmd == "requeue":
        print(json.dumps(requeue(a.task_id, a.note)))
    elif a.cmd == "status":
        q = queue()
        print(json.dumps([{"task_id": r["task_id"], "state": r["state"], "result": r.get("minimum_result")} for r in q.list_all()], ensure_ascii=False, indent=1))
    elif a.cmd == "verify-messages":
        print(json.dumps(messages.verify_chain()))


if __name__ == "__main__":
    main()

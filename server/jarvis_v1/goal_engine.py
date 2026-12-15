"""NEXUS Goal-to-Mission Engine (first autonomous mission 01). Turns ONE declared goal into bounded missions on the ORIGINAL structures:
the TaskQueue (via Orchestrator.submit_idempotent) and the Work Graph (via ExecutionControl.register), with the SAME id in both. No new queue, registry or router:
the executor of each mission is chosen at dispatch time by orchestrator_v1.core.router.route (deterministic workflow first, then a capable local agent, then an
explicit escalation), so competence-based selection stays where it already lives.

Honest scope:
  * decomposition is TEMPLATE-BASED and deterministic. A free-form natural-language goal is NOT decomposed (no model is called here); an unknown template is refused.
  * a mission that needs judgement or code (PROPOSE, IMPLEMENT, REVIEW) is created without a deterministic action: the router escalates it, it is never executed here.
  * REVIEW carries approval_required=EXPLICIT_USER_APPROVAL and is blocked on `review:independent` by the non-blocking policy: it is never completed by this engine.
  * instantiate() is idempotent: the same goal twice creates nothing new."""
import re
from datetime import datetime, timezone

GOAL_RE = re.compile(r"^GOAL_[A-Za-z0-9]{1,40}$")
FORBIDDEN_PREFIXES = ("MQL5/", ".git/", "secrets/", "credentials", "holdout", "locked_validation")
FORBIDDEN_FRAGMENTS = (".env", "token", "password", "secret", "..")
MAX_FILES = 8
# Runner-side pytest flags (provided by the executor's environment, never by the goal author): only a private base temp dir and no cache provider.
TEST_ARG_RE = re.compile(r"""^--basetemp=[A-Za-z]:[\\/][^"'<>|*?;&`]{3,200}$""")
TEMPLATES = ("capability_gap_fix",)


class GoalError(ValueError):
    pass


def _path_ok(p):
    if not isinstance(p, str) or not p or p.startswith(("/", "\\")) or ":" in p or "\\" in p:
        return False
    low = p.lower()
    return not (low.startswith(tuple(x.lower() for x in FORBIDDEN_PREFIXES)) or any(f in low for f in FORBIDDEN_FRAGMENTS))


def validate_goal(goal):
    if not isinstance(goal, dict):
        raise GoalError("goal must be an object")
    if not isinstance(goal.get("goal_id"), str) or not GOAL_RE.fullmatch(goal["goal_id"]):
        raise GoalError("goal_id")
    for key in ("title", "objective", "created_by", "tenant_id"):
        if not isinstance(goal.get(key), str) or not goal[key].strip():
            raise GoalError(key)
    if goal.get("template") not in TEMPLATES:
        raise GoalError("unknown template: free-form goals are not decomposed")
    params = goal.get("params")
    if not isinstance(params, dict):
        raise GoalError("params")
    for key, prefix in (("target_files", ""), ("test_files", "server/tests/test_")):
        files = params.get(key)
        if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES or len(set(files)) != len(files):
            raise GoalError(key)
        if any(not _path_ok(f) or not f.startswith(prefix) or not f.endswith(".py") for f in files):
            raise GoalError("%s: path outside the allowed perimeter" % key)
    if goal.get("premium_allowed", False) is not False:
        raise GoalError("premium_allowed must be False for a bounded autonomous mission")
    return goal


def _suffix(goal_id):
    return goal_id[len("GOAL_"):]


def validate_test_args(args):
    """Only [`"-p`", `"no:cacheprovider`"] and one `"--basetemp=<absolute path>`" are accepted; anything else (-c, --rootdir, --import-mode, -x, plugins) is refused."""
    args = list(args or [])
    if args == []:
        return []
    ok = (len(args) == 3 and args[0] == "-p" and args[1] == "no:cacheprovider" and isinstance(args[2], str) and TEST_ARG_RE.fullmatch(args[2]) and ".." not in args[2])
    if not ok:
        raise GoalError("test_args outside the allowed flags")
    return args


def plan_goal(goal, test_args=None):
    """Pure and deterministic: the ordered missions of the goal. No I/O, no model."""
    validate_goal(goal)
    runner_args = validate_test_args(test_args)
    sid, params = _suffix(goal["goal_id"]), goal["params"]
    targets, tests = params["target_files"], params["test_files"]
    task = lambda step: "TASK_%s_%s" % (sid, step)  # noqa: E731
    return [
        dict(step="ANALYZE", id=task("ANALYZE"), kind="ANALYSIS", role="analyst", deps=[], action="check_files_exist",
             params={"paths": targets + tests}, task_type="RESEARCH", executor="TIER0_DETERMINISTIC", caps=["file_inventory"],
             risk=("A0", "NONE", "NONE"), approval="AUTO", complexity="TRIVIAL", files=[],
             criteria=["every target and test file exists in the isolated workspace"], artifacts=["RESULT_PACKET_V1"]),
        dict(step="PROPOSE", id=task("PROPOSE"), kind="PROPOSAL", role="architect", deps=[task("ANALYZE")], action=None, params=None,
             task_type="DOCUMENTATION", executor="TIER3_CLAUDE", caps=["gap_analysis"], risk=("A1", "LOW", "NONE"), approval="REVIEW_REQUIRED",
             complexity="SMALL", files=[], criteria=["the gap, the evidence and the minimal correction are written down"],
             artifacts=["RESULT_PACKET_V1"]),
        dict(step="IMPLEMENT", id=task("IMPLEMENT"), kind="IMPLEMENTATION", role="implementer", deps=[task("PROPOSE")], action=None, params=None,
             task_type="CODE", executor="TIER3_CLAUDE", caps=["python_implementation"], risk=("A2", "LOW", "MEDIUM"), approval="REVIEW_REQUIRED",
             complexity="MEDIUM", files=targets + tests, criteria=["only allowed files changed", "the correction is implemented in the isolated workspace"],
             artifacts=["RESULT_PACKET_V1"]),
        dict(step="TEST", id=task("TEST"), kind="VERIFICATION", role="tester", deps=[task("IMPLEMENT")], action="run_pytest",
             params={"test_path": tests[0], "extra_args": tests[1:] + runner_args}, task_type="MAINTENANCE", executor="TIER0_DETERMINISTIC",
             caps=["pytest_runner"], risk=("A0", "NONE", "NONE"), approval="AUTO", complexity="SMALL", files=[],
             criteria=["the relevant tests pass"], artifacts=["RESULT_PACKET_V1"]),
        dict(step="REVIEW", id=task("REVIEW"), kind="REVIEW", role="reviewer", deps=[task("TEST")], action=None, params=None,
             task_type="APPROVAL", executor="SPECIALIST", caps=["independent_review"], risk=("A1", "LOW", "NONE"), approval="EXPLICIT_USER_APPROVAL",
             complexity="SMALL", files=[], criteria=["an independent reviewer (not the author) returned a verdict with a bound receipt"],
             artifacts=["RESULT_PACKET_V1"]),
        dict(step="DELIVER", id=task("DELIVER"), kind="DELIVERY", role="deliverer", deps=[task("REVIEW")], action="check_files_exist",
             params={"paths": targets + tests}, task_type="MAINTENANCE", executor="TIER0_DETERMINISTIC", caps=["file_inventory"],
             risk=("A0", "NONE", "NONE"), approval="AUTO", complexity="TRIVIAL", files=[],
             criteria=["the delivered files are present"], artifacts=["RESULT_PACKET_V1"]),
    ]


def _manifest(goal, m):
    risk, scientific, code = m["risk"][0], "NONE", m["risk"][1] if m["step"] != "IMPLEMENT" else m["risk"][2]
    return {"task_id": m["id"], "title": "%s: %s" % (goal["title"], m["step"]), "objective": goal["objective"], "task_type": m["task_type"],
            "priority": "NORMAL", "risk_level": risk, "scientific_risk": scientific, "code_risk": code, "financial_risk": "NONE",
            "required_capabilities": m["caps"], "deterministic_tools_available": m["action"] is not None, "repo_scope": "isolated-workspace",
            "files_allowed": m["files"], "files_forbidden": ["MQL5/**", "**/.env", "**/*secret*", "**/*token*"], "dependencies": m["deps"],
            "blockers": [], "expected_artifacts": m["artifacts"], "success_criteria": m["criteria"], "verifier": "deterministic",
            "estimated_complexity": m["complexity"], "estimated_runtime": "5m", "premium_allowed": False, "preferred_executor": m["executor"],
            "fallback_executors": [], "approval_required": m["approval"], "created_by": goal["created_by"],
            "created_at": datetime.now(timezone.utc).isoformat(), "tenant_id": goal["tenant_id"], "account_scope_id": None}


class GoalEngine:
    def __init__(self, orchestrator, control, policy=None, test_args=None):
        self.orch, self.control, self.policy = orchestrator, control, policy
        self.test_args = validate_test_args(test_args)

    def instantiate(self, goal):
        """Create (or find) every mission in the queue and the work graph. Idempotent. Returns a summary; never executes anything."""
        from orchestrator_v1.core.shared_cognitive_state import SharedCognitiveState
        plan = plan_goal(goal, self.test_args)
        scope = "goal:%s:%s" % (goal["goal_id"], goal["tenant_id"])
        created, existing = [], []
        for m in plan:
            task_id, was_created = self.orch.submit_idempotent(
                _manifest(goal, m), idempotency_scope=scope, idempotency_key=m["step"], dependencies=m["deps"],
                action=m["action"], action_params=m["params"])
            (created if was_created else existing).append(task_id)
            self.control.register({
                "id": m["id"], "title": "%s: %s" % (goal["title"], m["step"]), "kind": m["kind"], "status": "BACKLOG",
                "owner": {"agent_id": "role:" + m["role"]}, "completion_criteria": m["criteria"], "dependencies": m["deps"], "blockers": [],
                "provenance": SharedCognitiveState.provenance("goal_engine", reference=goal["goal_id"])},
                idempotency_key="goal-%s-%s" % (goal["goal_id"], m["step"]))
        blocked = None
        if self.policy is not None:
            review = next(m for m in plan if m["step"] == "REVIEW")
            blocked = self.policy.block(review["id"], "REVIEW", ["review:independent"], "an independent reviewer is required; this engine never completes it")
        return {"goal_id": goal["goal_id"], "missions": [m["id"] for m in plan], "created": created, "existing": existing, "review_block": blocked}

    def status(self, goal):
        rows = []
        for m in plan_goal(goal, self.test_args):
            record = self.orch.queue.get(m["id"])
            rows.append({"id": m["id"], "step": m["step"], "role": m["role"], "state": record["state"], "action": m["action"] or "ESCALATION"})
        done = sum(1 for r in rows if r["state"] == "COMPLETED")
        return {"goal_id": goal["goal_id"], "done": done, "total": len(rows), "missions": rows}

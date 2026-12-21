"""DA01 Delegated Authority: an authentic, bounded, revocable operational delegation from the owner to Jarvis.

Authority chain (no impersonation, no fake session):
  owner --(authenticated Jarvis Mobile session, login within STEP_UP_S)--> signed delegation --> Jarvis operator identity
  "jarvis-operator:<delegation_id>" acting ONLY inside the perimeter. The owner's session token is never stored; only
  its session id is recorded as issuer evidence. Jarvis can never issue, widen or extend a delegation.

A delegation defines: objectives, departments, capabilities/tools, repositories and file globs, compute resources,
premium budget (must be 0), duration/expiry, revision. It is HMAC-signed with a key that only this module uses; any
alteration of the stored record breaks the signature. Revocation and STOP are checked at every step of execution.
Every operator action is appended to a hash-chained activity log.
"""
import fnmatch
import hashlib
import hmac
import json
import re
import secrets
import time

from . import auth, common

STEP_UP_S = 900
MAX_DURATION_S = 7 * 86400
DEPARTMENTS = {"trading", "engineering", "chart", "research", "platform"}
TOOLS = {"local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "deterministic_worker", "knowledge", "mission_factory",
         "team_exchange"}
FORBIDDEN_TOOLS = {"premium_models", "broker", "market_data", "holdout", "network", "promotion", "canonical_migration", "credential_access"}
ID_RE = re.compile(r"^DLG-[0-9a-f]{12}$")


class DelegationError(Exception):
    def __init__(self, reason, detail=None):
        super().__init__(reason)
        self.reason, self.detail = reason, detail or {}


def _dir():
    d = common.state_dir() / "delegations"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _key():
    p = common.state_dir() / "delegation_key.bin"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(secrets.token_bytes(32))
    k = p.read_bytes()
    if len(k) != 32:
        raise DelegationError("KEY_INVALID")
    return k


SIGNED = ("delegation_id", "revision", "issued_by", "issued_at", "expires_at", "objectives", "departments", "tools", "repositories",
          "file_globs", "mission_patterns", "resources", "premium_budget_eur", "operator", "supersedes")


def _sign(rec):
    body = json.dumps({k: rec.get(k) for k in SIGNED}, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(_key(), body, hashlib.sha256).hexdigest()


def _owner(token):
    """The owner must be present: a valid Jarvis Mobile session opened within STEP_UP_S. Returns the session record."""
    s = auth.session_for(token)
    if not s:
        raise DelegationError("OWNER_SESSION_REQUIRED")
    if time.time() - s.get("created", 0) > STEP_UP_S:
        raise DelegationError("REAUTH_REQUIRED")
    return s


def _validate_spec(spec):
    if not isinstance(spec, dict):
        raise DelegationError("SPEC_INVALID")
    objs = spec.get("objectives")
    if not isinstance(objs, list) or not 1 <= len(objs) <= 12 or not all(isinstance(o, str) and 3 <= len(o) <= 300 for o in objs):
        raise DelegationError("OBJECTIVES_INVALID")
    deps = spec.get("departments")
    if not isinstance(deps, list) or not deps or not set(deps) <= DEPARTMENTS:
        raise DelegationError("DEPARTMENTS_INVALID")
    tools = spec.get("tools")
    if not isinstance(tools, list) or not tools or not set(tools) <= TOOLS or set(tools) & FORBIDDEN_TOOLS:
        raise DelegationError("TOOLS_INVALID")
    if spec.get("premium_budget_eur", 0) != 0:
        raise DelegationError("PREMIUM_BUDGET_MUST_BE_ZERO")
    pats = spec.get("mission_patterns")
    if not isinstance(pats, list) or not pats or not all(isinstance(p, str) and re.fullmatch(r"[A-Z]{2,3}-[0-9A-Z*?\[\]-]{1,12}", p) for p in pats):
        raise DelegationError("MISSION_PATTERNS_INVALID")
    repos = spec.get("repositories")
    if not isinstance(repos, list) or not repos or not all(isinstance(r, str) and r and ".." not in r for r in repos):
        raise DelegationError("REPOSITORIES_INVALID")
    globs = spec.get("file_globs")
    if not isinstance(globs, list) or not globs or not all(isinstance(g, str) and g and ".." not in g and not g.startswith(("/", "\\")) for g in globs):
        raise DelegationError("FILE_GLOBS_INVALID")
    res = spec.get("resources") or {}
    if not (isinstance(res.get("max_ram_gb"), (int, float)) and 1 <= res["max_ram_gb"] <= 16 and type(res.get("max_missions")) is int
            and 1 <= res["max_missions"] <= 50 and type(res.get("max_inferences_per_mission")) is int and 1 <= res["max_inferences_per_mission"] <= 40):
        raise DelegationError("RESOURCES_INVALID")
    dur = spec.get("duration_s")
    if type(dur) is not int or not 60 <= dur <= MAX_DURATION_S:
        raise DelegationError("DURATION_INVALID")
    return spec


def issue(owner_token, spec, supersedes=None):
    """Owner (present, recent login) authorizes a delegation. Returns the signed record."""
    s = _owner(owner_token)
    _validate_spec(spec)
    now = time.time()
    did = "DLG-" + secrets.token_hex(6)
    rec = {"delegation_id": did, "revision": 1 if not supersedes else supersedes["revision"] + 1,
           "issued_by": "owner@jarvis-mobile:session:%s" % s["id"], "issued_at": int(now), "expires_at": int(now + spec["duration_s"]),
           "objectives": spec["objectives"], "departments": sorted(spec["departments"]), "tools": sorted(spec["tools"]),
           "repositories": spec["repositories"], "file_globs": spec["file_globs"], "mission_patterns": spec["mission_patterns"],
           "resources": spec["resources"], "premium_budget_eur": 0, "operator": "jarvis-operator:" + did,
           "supersedes": supersedes["delegation_id"] if supersedes else None}
    rec["signature"] = _sign(rec)
    common.atomic_write_json(_dir() / (did + ".json"), rec)
    activity(did, "ISSUED", {"by": rec["issued_by"], "expires_at": rec["expires_at"], "supersedes": rec["supersedes"]})
    return rec


def modify(owner_token, delegation_id, changes):
    """A modification is a NEW signed revision (owner present); the old one is revoked atomically."""
    old = load(delegation_id, verify_active=True)
    spec = {k: old[k] for k in ("objectives", "departments", "tools", "repositories", "file_globs", "mission_patterns", "resources")}
    spec["duration_s"] = max(60, old["expires_at"] - int(time.time()))
    spec.update(changes or {})
    new = issue(owner_token, spec, supersedes=old)
    _revoke_record(delegation_id, "SUPERSEDED by %s" % new["delegation_id"], new["issued_by"])
    return new


def revoke(owner_token, delegation_id, reason="revoked by owner"):
    s = auth.session_for(owner_token)                     # revocation never needs step-up: stopping must stay easy
    if not s:
        raise DelegationError("OWNER_SESSION_REQUIRED")
    load(delegation_id, verify_active=False)
    _revoke_record(delegation_id, reason, "owner@jarvis-mobile:session:%s" % s["id"])
    return {"delegation_id": delegation_id, "revoked": True}


def _revoke_record(did, reason, by):
    common.append_jsonl(_dir() / "revocations.jsonl", {"delegation_id": did, "at": int(time.time()), "reason": reason, "by": by})
    activity(did, "REVOKED", {"reason": reason, "by": by})


def revoked(did):
    return any(r.get("delegation_id") == did for r in common.read_jsonl(_dir() / "revocations.jsonl"))


def load(did, verify_active=True):
    if not isinstance(did, str) or not ID_RE.fullmatch(did):
        raise DelegationError("DELEGATION_ID_INVALID")
    rec = common.read_json(_dir() / (did + ".json"), None)
    if not rec:
        raise DelegationError("DELEGATION_UNKNOWN")
    if not hmac.compare_digest(str(rec.get("signature", "")), _sign(rec)) or rec.get("delegation_id") != did:
        raise DelegationError("DELEGATION_TAMPERED")
    if rec.get("premium_budget_eur") != 0 or set(rec.get("tools") or []) & FORBIDDEN_TOOLS:
        raise DelegationError("DELEGATION_TAMPERED")
    if verify_active:
        if revoked(did):
            raise DelegationError("DELEGATION_REVOKED")
        if time.time() >= rec["expires_at"]:
            raise DelegationError("DELEGATION_EXPIRED")
        if common.stop_requested():
            raise DelegationError("STOP_PRESENT")
    return rec


def active():
    out = []
    for p in sorted(_dir().glob("DLG-*.json")):
        try:
            out.append(load(p.stem))
        except DelegationError:
            continue
    return out


def _mission_files(mission):
    mt = (mission.get("microtasks") or [{}])[0]
    return list(mt.get("files_allowed") or [])


def perimeter_check(rec, mission):
    """None if the mission is inside the delegation, else the reason it needs a NEW authorization."""
    mid = mission.get("mission_id", "")
    if not any(fnmatch.fnmatchcase(mid, p) for p in rec["mission_patterns"]):
        return "MISSION_NOT_IN_DELEGATION"
    tags = set(mission.get("tags") or [])
    dept = "trading" if (mid.startswith("TR-") or "trading" in tags) else ("chart" if "chart" in tags else "engineering")
    if dept not in rec["departments"]:
        return "DEPARTMENT_NOT_DELEGATED:" + dept
    integrates = bool(mission.get("microtasks")) and mission.get("integration_authorized") is not False and not mid.startswith(("TR-", "LDC-"))
    if integrates and "git_candidate_commit" not in rec["tools"]:
        return "TOOL_NOT_DELEGATED:git_candidate_commit"
    if mission.get("microtasks") and not {"local_models", "appcontainer_tests", "hidden_oracle"} <= set(rec["tools"]):
        return "TOOL_NOT_DELEGATED:local_models/appcontainer_tests/hidden_oracle"
    if mission.get("deterministic") and "deterministic_worker" not in rec["tools"]:
        return "TOOL_NOT_DELEGATED:deterministic_worker"
    for f in _mission_files(mission):
        if f.startswith("(addestramento)"):
            continue
        if not any(fnmatch.fnmatchcase(f, g) for g in rec["file_globs"]):
            return "FILE_NOT_DELEGATED:" + f
    for mt in mission.get("microtasks") or []:
        b = mt.get("budget") or {}
        worst = 2 * int(b.get("implementation_attempts", 0)) + int(b.get("review_rounds", 0)) + 1     # implement+diagnose, reviews, arbiter
        if worst > rec["resources"]["max_inferences_per_mission"]:
            return "RESOURCES_EXCEED_DELEGATION"
    return None


def activity(did, kind, detail):
    p = _dir() / (did + ".activity.jsonl")
    rows = common.read_jsonl(p)
    prev = rows[-1]["hash"] if rows else "0" * 64
    rec = {"seq": len(rows) + 1, "at": common.now_iso(), "delegation_id": did, "actor": "jarvis-operator:" + did if kind not in ("ISSUED", "REVOKED") else detail.get("by"),
           "kind": kind, "detail": detail, "prev": prev}
    rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    common.append_jsonl(p, rec)
    return rec


def verify_activity(did):
    prev = "0" * 64
    for r in common.read_jsonl(_dir() / (did + ".activity.jsonl")):
        h = r.pop("hash", None)
        if r.get("prev") != prev or hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False).encode()).hexdigest() != h:
            return False
        prev = h
    return True


def view(rec):
    return {k: rec.get(k) for k in SIGNED} | {"active": not revoked(rec["delegation_id"]) and time.time() < rec["expires_at"],
                                              "revoked": revoked(rec["delegation_id"]), "seconds_left": max(0, rec["expires_at"] - int(time.time()))}

"""WF-06 / items 5-6: how an EXTERNAL desktop executor (Freefall / Parachuting / OpenUltron as adapted by ChatGPT) may be admitted. This module DECIDES; it
never starts, imports or calls any desktop tool, and it owns no capability: the adapted components stay ChatGPT's. It reuses, and does not replace:
  * principal_admission (claim-bound principal, `admit(kinds)` + `principal.check(full=True)`),
  * the effect gate used by every other effect point (`effect_gate() is True`),
  * trading_action_gate.broker_effect_reason (broker / order text and structured intent),
  * the protective STOP (carried by `admit`, which the runtime composes with guarded_admit).
Fail-closed: every uncertainty is a denial with a stable reason; an allow is never a licence to execute, only the absence of a reason to refuse."""
from __future__ import annotations

import json
import re
from pathlib import Path

ACTION_READ = "READ_SCREEN"          # observation only
ACTION_INPUT = "INPUT"               # keyboard/mouse: an EFFECT, needs the effect gate
ACTION_CLASSES = {ACTION_READ: "read", ACTION_INPUT: "effect"}
KIND = "desktop_action"              # the admission kind a claim must carry

# TC-01: the declared capability ids (contracts/desktop_capabilities_v1.json) and the admission class they fall in. Conservative: only a pure screen read is READ;
# a visual guide (draws on the screen), accessibility (can invoke controls) and input are all EFFECT-class and need the gate. `voice_interface` (microphone) and
# any id not listed have NO class and are refused outright (DESKTOP_ACTION_CLASS_UNKNOWN): admitting a new kind of effect is a decision, not a default.
CAPABILITY_ACTION_CLASS = {
    "desktop_screen_read": ACTION_READ,
    "desktop_visual_guide": ACTION_INPUT,
    "desktop_accessibility": ACTION_INPUT,
    "desktop_input": ACTION_INPUT,
}


def action_class_for(capability):
    return CAPABILITY_ACTION_CLASS.get(capability)

# Never a target, whatever the request says: the Owner's protected processes and anything that can trade. Matched case-insensitively on process and title.
PROTECTED_TARGETS = ("metatester", "metaeditor", "terminal64", "metatrader", "teamviewer", "desktopcommander", "desktop commander")

_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def load_manifest(path):
    """Declared desktop capabilities, validated row by row. Missing, unreadable or invalid -> nothing registered (never an error that hides the rest of the
    graph, never a guess). Any availability / authorisation / test claim in a row is IGNORED: registering a provider grants nothing."""
    p = Path(path)
    if not p.is_file():
        return []
    try:
        document = json.loads(p.read_text(encoding="utf-8"))
        rows = document.get("providers") if isinstance(document, dict) else None
    except (OSError, ValueError):
        return []
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        ident, commit, repo = row.get("id"), row.get("source_commit"), row.get("source_repository")
        caps, effects = row.get("capabilities"), row.get("side_effects")
        if not (isinstance(ident, str) and _ID.match(ident) and isinstance(commit, str) and _SHA.match(commit)
                and isinstance(repo, str) and repo.strip() and isinstance(caps, list) and caps
                and all(isinstance(c, str) and _ID.match(c) for c in caps) and isinstance(effects, list)
                and all(isinstance(e, str) and e for e in effects)):
            continue
        out.append({"id": ident, "source_repository": repo, "source_commit": commit, "capabilities": list(caps), "side_effects": list(effects)})
    return out


def _deny(reason, **extra):
    return dict({"allowed": False, "reason": reason, "executed": False}, **extra)


def authorize_desktop_action(request, *, admit, effect_gate=None, broker_reason=None):
    """-> {"allowed", "reason", "executed": False, ...}. `admit` is the runtime's claim-bound admission (raises AdmissionDenied)."""
    if broker_reason is None:
        from jarvis_v1.trading_action_gate import broker_effect_reason as broker_reason
    from jarvis_v1.principal_admission import AdmissionDenied

    if not isinstance(request, dict):
        return _deny("DESKTOP_REQUEST_INVALID")
    action_class = request.get("action_class")
    if action_class not in ACTION_CLASSES:
        return _deny("DESKTOP_ACTION_CLASS_UNKNOWN")
    target = request.get("target")
    process = _norm(target.get("process")) if isinstance(target, dict) else ""
    title = _norm(target.get("window_title")) if isinstance(target, dict) else ""
    if not process:
        return _deny("DESKTOP_TARGET_UNIDENTIFIED")              # an action on "whatever is in front" is never admitted
    if any(p in process or p in title for p in PROTECTED_TARGETS):
        return _deny("DESKTOP_TARGET_PROTECTED")
    parts = [request.get("description"), request.get("text")]
    if "action_intent" in request:
        parts.append({"action_intent": request["action_intent"]})      # the gate looks for the KEY inside a node, not for the bare value
    if "trading_intent" in request:
        parts.append({"trading_intent": request["trading_intent"]})
    reason = broker_reason(*parts)
    if reason:
        return _deny("DESKTOP_BROKER_EFFECT_BLOCKED:" + str(reason))
    try:
        principal = admit((KIND,))
        principal.check(full=True)
    except AdmissionDenied as exc:
        return _deny("ADMISSION_DENIED:" + str(getattr(exc, "reason", exc)))
    if ACTION_CLASSES[action_class] == "effect":
        if effect_gate is None:
            return _deny("DESKTOP_EFFECT_GATE_REQUIRED")          # an input action without a gate is not admitted at all
        try:
            gate_open = effect_gate() is True
        except Exception:  # noqa: BLE001 - a gate that errors is closed
            gate_open = False
        if not gate_open:
            return _deny("AUTHORIZATION_LOST_BEFORE_DESKTOP_EFFECT")
    return {"allowed": True, "reason": "ADMITTED_NOT_EXECUTED", "executed": False, "action_class": action_class,
            "admission": {"proof_kind": principal.proof_kind, "task_id": principal.task_id, "proof_id": principal.proof_id}}

"""Offline Cursor Agent CLI adapter.

The module builds one argv list for a future Cursor Agent CLI plan request
and, in this phase, can start only a fake host. It does not route, queue,
approve, push, merge, deploy, or talk to a broker.

A working-directory check is a policy check. It is not a sandbox, and this
module does not call the directory a sandbox. The real Cursor CLI, when a
later phase is authorized to run it, inherits the Windows user privileges.
``--mode plan`` together with ``--print`` is the documented headless form
on CLI 2026.11.10-731fb78. It does not promise a write-free process: the
official headless contract says print mode can write inside the workspace.
``--sandbox`` is not passed. It controls command execution, not the Windows
process. The installed help does not document an end-of-options marker, so
the prompt is only the final argv element, and a prompt whose first
non-space character is ``-`` is rejected. This module does not read or
export secrets, and it does not pass the parent environment to the child.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

from core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from .ministral_task_compiler import encode_bounded_output
from .trading_action_gate import broker_capability_reason, broker_effect_reason

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CURSOR_REQUEST = re.compile(r"\bdelega(?:re)? a cursor\b", re.I)
_PRIVILEGED = re.compile(
    r"\b(?:push|merge|deploy|rilascio|self-update|selfupdate)\b", re.I)
_REAL_CLI_NAMES = frozenset({
    "agent.ps1", "agent.cmd", "agent.exe",
    "cursor-agent.ps1", "cursor-agent.cmd", "cursor-agent.exe",
})
_DENIED_OPTIONS = frozenset({
    "--force", "-f", "--always-approve", "--llm-approve", "--auto-approve",
    "--yolo", "--resume", "--continue", "--api-key", "--header", "-H",
    "--endpoint", "-e", "--model", "--stream-partial-output",
})
_FIXED_OPTIONS = ("--mode", "plan", "--print", "--output-format", "text")
_FIXED_FLAGS = frozenset({"--mode", "--print", "--output-format"})
_CHILD_ENV_KEYS = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
POLICY_CAPABILITY = "cursor_plan_readonly"
ROUTING_CAPABILITIES = ("summaries",)


class CursorCliRejected(PermissionError):
    """The offline policy refused to build or start a command."""


def is_cursor_offline_request(text: str) -> bool:
    return bool(_CURSOR_REQUEST.search(text or ""))


def privileged_external_agent_request(text: str) -> bool:
    return bool(_PRIVILEGED.search(text or ""))


def _real_cli_path(path: Path) -> bool:
    if path.name.lower() in _REAL_CLI_NAMES:
        return True
    return "cursor-agent" in {part.lower() for part in path.parts}


def _prompt_rejection(prompt: str) -> str | None:
    if not isinstance(prompt, str) or "\x00" in prompt or not prompt.strip():
        return "prompt is empty"
    if prompt.lstrip().startswith("-"):
        return "prompt looks like a CLI option"
    return None


def build_argv(executable: str, prompt: str, *, prefix: tuple[str, ...] = (),
               extra_options: tuple[str, ...] | None = None) -> list[str]:
    """Return one argv list. The prompt is a single final argument.

    ``extra_options`` exists so a caller that tries to append flags is
    rejected. User text is never split. The installed CLI help does not
    document ``--``, so a prompt that could be parsed as an option is
    rejected instead of being escaped with that marker.
    """
    if extra_options:
        raise CursorCliRejected("user text cannot add CLI flags")
    if not isinstance(executable, str) or not executable.strip():
        raise CursorCliRejected("executable path is missing")
    rejection = _prompt_rejection(prompt)
    if rejection:
        raise CursorCliRejected(rejection)
    seen: set[str] = set()
    for item in prefix:
        if not isinstance(item, str) or not item.strip():
            raise CursorCliRejected("command prefix is invalid")
        if item in _DENIED_OPTIONS or item.startswith("--force") or item.startswith("-"):
            raise CursorCliRejected("denied option")
        if item in _FIXED_FLAGS or item in seen:
            raise CursorCliRejected("duplicated option")
        seen.add(item)
    argv = [executable, *prefix, *_FIXED_OPTIONS, prompt]
    for item in argv[1:-1]:
        if item in _DENIED_OPTIONS or item.startswith("--force"):
            raise CursorCliRejected("denied option")
    if "--" in argv or argv[-1] != prompt:
        raise CursorCliRejected("prompt boundary failed")
    if any(argv.count(flag) != 1 for flag in _FIXED_FLAGS):
        raise CursorCliRejected("duplicated option")
    return argv


def _child_env() -> dict[str, str]:
    return {key: os.environ[key] for key in _CHILD_ENV_KEYS if os.environ.get(key)}


def authorization_failure(record: dict) -> str | None:
    """None when the offline fake may start. This is not task approval."""
    manifest = record.get("manifest") or {}
    params = record.get("action_params") or {}
    capabilities = list(manifest.get("required_capabilities") or [])
    if capabilities != list(ROUTING_CAPABILITIES):
        return "capability"
    if broker_capability_reason(capabilities):
        return "capability"
    if params.get("allowed_capability") != POLICY_CAPABILITY:
        return "capability"
    if params.get("external_agent") != "cursor_cli_offline":
        return "external_agent"
    if params.get("external_agent_authorized") is not True:
        return "external_agent"
    if params.get("task_approval_is_agent_grant") is True:
        return "external_agent"
    if params.get("agent_invocation_policy") != "offline_fake_only":
        return "policy"
    if params.get("repo_access") is not False:
        return "workspace"
    objective = manifest.get("objective") or ""
    if broker_effect_reason(objective):
        return "broker"
    if privileged_external_agent_request(objective):
        return "privileged"
    if manifest.get("approval_required") == "AUTO":
        return "policy"
    return None


class CursorCliAdapter:
    """Start the configured fake. The real Cursor CLI names are refused."""

    def __init__(self, *, executable, script, workspace, allowed_root, ledger,
                 timeout_seconds=5):
        self.executable = Path(executable)
        self.script = Path(script)
        self.workspace = Path(workspace)
        self.allowed_root = Path(allowed_root)
        self.ledger = ledger
        self.timeout_seconds = timeout_seconds
        self.commands: list[list[str]] = []
        self._done: dict[str, dict] = {}

    def execute(self, record: dict) -> dict:
        task_id = record["task_id"]
        if task_id in self._done:
            cached = dict(self._done[task_id])
            cached["ledger_written"] = True
            return cached
        started = time.monotonic()
        try:
            result = self._execute_once(record, started)
        except CursorCliRejected as exc:
            result = self._failure(task_id, "denied", str(exc), started)
        self._done[task_id] = result
        return dict(result)

    def _execute_once(self, record: dict, started: float) -> dict:
        task_id = record["task_id"]
        reason = authorization_failure(record)
        if reason:
            raise CursorCliRejected(reason)
        prompt = (record.get("manifest") or {}).get("objective") or ""
        if _real_cli_path(self.executable) or _real_cli_path(self.script):
            raise CursorCliRejected("real Cursor CLI is outside this offline phase")
        if not self.executable.is_file():
            return self._failure(task_id, "unavailable", "executable unavailable", started)
        if self.executable.resolve() != Path(sys.executable).resolve():
            raise CursorCliRejected("offline host")
        cwd = self._authorized_cwd()
        script = self.script.resolve()
        if not script.is_file() or self.allowed_root.resolve() not in script.parents:
            return self._failure(task_id, "unavailable", "executable unavailable", started)
        argv = build_argv(str(self.executable.resolve()), prompt, prefix=(str(script),))
        self.commands.append(list(argv))
        try:
            completed = subprocess.run(
                argv, cwd=str(cwd), shell=False, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout_seconds,
                check=False, env=_child_env() | {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        except subprocess.TimeoutExpired:
            return self._failure(task_id, "timeout", "timeout", started)
        except OSError:
            return self._failure(task_id, "unavailable", "executable unavailable", started)
        return self._interpret(task_id, completed.returncode, completed.stdout or "", started)

    def _authorized_cwd(self) -> Path:
        cwd = self.workspace.resolve()
        root = self.allowed_root.resolve()
        repo = _REPO_ROOT.resolve()
        if cwd == repo or root == repo:
            raise CursorCliRejected("repository root is not a fixture")
        if cwd != root and root not in cwd.parents:
            raise CursorCliRejected("working directory is outside the authorized fixture")
        if not cwd.is_dir():
            raise CursorCliRejected("working directory is missing")
        return cwd

    def _interpret(self, task_id: str, returncode: int, stdout: str, started: float) -> dict:
        lines = stdout.splitlines()
        if returncode == 0 and len(lines) >= 2 and lines[0] == "CURSOR_OFFLINE_OK" and lines[1].strip():
            summary = lines[1].strip()
            self._ledger(task_id, "ok", summary)
            return self._result(True, summary, None, "ok", started)
        outcome = "malformed" if returncode == 0 else "agent_error"
        self._ledger(task_id, outcome, "")
        return self._result(False, "", outcome, outcome, started)

    def _failure(self, task_id: str, outcome: str, error: str, started: float) -> dict:
        self._ledger(task_id, outcome, "")
        return self._result(False, "", error, outcome, started)

    def _result(self, success: bool, response_text: str, error, outcome: str,
                started: float) -> dict:
        return {
            "success": success,
            "model": "cursor-cli-offline",
            "response_text": response_text,
            "error": error,
            "wall_seconds": round(time.monotonic() - started, 3),
            "tool_label": "cursor_cli_offline",
            "outcome": outcome,
            "ledger_written": True,
        }

    def _ledger(self, task_id: str, outcome: str, excerpt: str) -> None:
        self.ledger.append("TOOL_USED", task_id, {
            "tool": "cursor_cli_offline",
            "task_id": task_id,
            "outcome": outcome,
            "provenance": "offline_fake",
            "mode": "plan",
            "prompt_boundary": "final_positional",
            "working_directory_is_sandbox": False,
            "push_enabled": False,
            "output_excerpt": excerpt[:240],
        }, actor="cursor_cli_offline_adapter")


class CursorCliOfflineHandler(LocalTaskHandler):
    """Local handler for action cursor_cli_offline. It does not call Ollama."""

    def __init__(self):
        self.adapter = None
        self._results: dict[str, dict] = {}

    def bind(self, adapter: CursorCliAdapter) -> None:
        self.adapter = adapter

    @property
    def offline_executor(self):
        return self

    def execute(self, record: dict) -> dict:
        task_id = record["task_id"]
        if task_id in self._results:
            cached = dict(self._results[task_id])
            cached["ledger_written"] = True
            return cached
        if self.adapter is None:
            result = {
                "success": False, "model": "cursor-cli-offline", "response_text": "",
                "error": "executable unavailable", "wall_seconds": 0.0,
                "tool_label": "cursor_cli_offline", "outcome": "unavailable",
                "ledger_written": False,
            }
        else:
            result = self.adapter.execute(record)
        self._results[task_id] = dict(result)
        return dict(result)

    def build_prompt(self, task_record) -> str:
        return (
            "Nessun modello va chiamato per questa azione. "
            "L'esecutore offline è un eseguibile finto, senza accesso al repository."
        )

    def verify(self, task_record, response_text) -> VerifyResult:
        reason = broker_effect_reason(response_text)
        if reason:
            return VerifyResult(False, errors=[f"model text is not a command: {reason}"],
                                is_logic_error=True)
        summary = (response_text or "").strip()
        if not summary:
            return VerifyResult(False, errors=["empty offline result"], is_logic_error=True)
        return VerifyResult(True, parsed_output={
            "summary": summary,
            "provenance": "offline_fake",
            "repo_access": False,
            "task_id": task_record["task_id"],
        })

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(
            "cursor_cli_offline", task_record["task_id"], verify_result.parsed_output)
        return ApplyResult(artifacts_created=[encoded], touches_real_repo_files=False,
                           proposal_only=False)

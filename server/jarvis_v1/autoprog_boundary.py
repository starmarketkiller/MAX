"""Confined local-programming boundary (RADAR-06 runner, Desktop Accelerator 02, Block B).

What this module claims, separately:

PREVENTION   only the authorized files exist in a fresh temp workspace; the child gets a scrubbed
             environment (no names containing KEY/TOKEN/SECRET/PASSWORD/CREDENTIAL), HOME/USERPROFILE/TEMP
             redirected, read-only attribute on non-writable files, stdin answers "n".
DETECTION    before/after inventory + SHA-256 of the workspace, canary files outside the workspace, and
             monitored profile directories; every change outside the writable set is a violation.
CONTAINMENT  a Windows Job Object bounds time, memory and process count and kills the whole tree.

What it does NOT do (and measures instead of declaring): the child still runs as the same Windows user, so it
can read any file that user can read and use the network. `probe_read_isolation` and `probe_network_isolation`
run a probe child under the same boundary and record what really happened. `nexus_material_gate` stays False
unless the probes prove denial. A diff check after the fact is detection, never confinement.
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CRED_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.I)
REL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")
RESERVED = {"CON", "PRN", "AUX", "NUL", *("COM%d" % i for i in range(1, 10)), *("LPT%d" % i for i in range(1, 10))}
MAX_FILE_BYTES = 1_000_000
BASE_ENV_KEYS = ("SystemRoot", "windir", "ComSpec", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


class BoundaryRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


# ------------------------------------------------------------------ paths and workspace
def check_rel(rel):
    if not isinstance(rel, str) or not REL.fullmatch(rel) or ".." in rel.split("/") or rel.endswith("/"):
        raise BoundaryRefused("PATH:" + str(rel)[:60])
    for part in rel.split("/"):
        if part in ("", ".", "..") or part.endswith(".") or part.split(".")[0].upper() in RESERVED:
            raise BoundaryRefused("PATH:" + rel)
    return rel


def _is_reparse(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 1024)


def _inside_git_repo(path):
    for parent in [path, *path.parents]:
        if (parent / ".git").exists():
            return True
    return False


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read_authorized(src_dir, rels, expected=None):
    """Read exactly the authorized files from a source directory (regular files only, size-capped)."""
    out = {}
    base = Path(src_dir)
    for rel in rels:
        check_rel(rel)
        p = base / rel
        walk = base
        for part in rel.split("/"):
            walk = walk / part
            if _is_reparse(walk):
                raise BoundaryRefused("SOURCE_LINK:" + rel)
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or _is_reparse(p) or st.st_size > MAX_FILE_BYTES:
            raise BoundaryRefused("SOURCE_NOT_REGULAR:" + rel)
        data = p.read_bytes()
        if expected is not None and sha256_bytes(data) != expected.get(rel):
            raise BoundaryRefused("SOURCE_HASH:" + rel)
        out[rel] = data
    return out


def build_workspace(root, sources, readable, writable, allowed_parent=None):
    """Create a fresh workspace containing only the authorized files. Returns the baseline manifest."""
    root = Path(root)
    parent = Path(allowed_parent or tempfile.gettempdir()).resolve()
    if root.exists() and any(root.iterdir()):
        raise BoundaryRefused("ROOT_NOT_EMPTY")
    root.mkdir(parents=True, exist_ok=True)
    resolved = root.resolve()
    if parent not in resolved.parents:
        raise BoundaryRefused("ROOT_OUTSIDE_TEMP")
    if _inside_git_repo(resolved):
        raise BoundaryRefused("ROOT_IN_GIT_REPO")
    readable = [check_rel(r) for r in readable]
    writable = [check_rel(w) for w in writable]
    if len({r.casefold() for r in readable}) != len(readable) or not set(writable) <= set(readable):
        raise BoundaryRefused("LISTS")
    if set(sources) != set(readable):
        raise BoundaryRefused("SOURCES_NE_READABLE")
    manifest = {}
    for rel in readable:
        data = sources[rel]
        if not isinstance(data, bytes) or len(data) > MAX_FILE_BYTES:
            raise BoundaryRefused("SOURCE_SIZE:" + rel)
        target = resolved / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if rel not in writable:
            os.chmod(target, stat.S_IREAD)          # prevention, weak: same user can undo it
        manifest[rel] = {"sha256": sha256_bytes(data), "bytes": len(data), "writable": rel in writable}
    return {"root": str(resolved), "files": manifest, "readable": readable, "writable": writable}


# ------------------------------------------------------------------ inventory
def inventory(root):
    files, links, dirs = {}, [], []
    base = Path(root)
    for cur, dnames, fnames in os.walk(base, followlinks=False):
        for name in list(dnames):
            p = Path(cur) / name
            rel = p.relative_to(base).as_posix()
            if _is_reparse(p):
                links.append(rel)
                dnames.remove(name)
            else:
                dirs.append(rel)
        for name in fnames:
            p = Path(cur) / name
            rel = p.relative_to(base).as_posix()
            if _is_reparse(p):
                links.append(rel)
                continue
            data = p.read_bytes()
            files[rel] = {"sha256": sha256_bytes(data), "bytes": len(data)}
    return {"files": files, "links": sorted(links), "dirs": sorted(dirs)}


def _shallow(path):
    """Cheap fingerprint of a monitored directory: names, sizes, mtimes (no content read)."""
    out = {}
    p = Path(path)
    if not p.exists():
        return out
    for cur, _d, fnames in os.walk(p, followlinks=False):
        for name in fnames:
            f = Path(cur) / name
            try:
                st = f.stat()
            except OSError:
                continue
            out[f.relative_to(p).as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


# ------------------------------------------------------------------ Job Object
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")
_k32.CreateJobObjectW.restype = wt.HANDLE
_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
_k32.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p]
_k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
_ntdll.NtResumeProcess.argtypes = [wt.HANDLE]
_k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
_k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
_k32.CloseHandle.argtypes = [wt.HANDLE]


class _IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("a", "b", "c", "d", "e", "f")]


class _BASIC(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class _EXT(ctypes.Structure):
    _fields_ = [("Basic", _BASIC), ("Io", _IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _make_job(max_procs, memory_mb):
    job = _k32.CreateJobObjectW(None, None)
    if not job:
        raise BoundaryRefused("JOB_CREATE")
    info = _EXT()
    info.Basic.LimitFlags = 0x8 | 0x100 | 0x2000          # ACTIVE_PROCESS | PROCESS_MEMORY | KILL_ON_JOB_CLOSE
    info.Basic.ActiveProcessLimit = max_procs
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    if not _k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise BoundaryRefused("JOB_LIMITS")
    return job


class _PIDS(ctypes.Structure):
    _fields_ = [("Assigned", wt.DWORD), ("InList", wt.DWORD), ("Ids", ctypes.c_size_t * 64)]


def _job_pids(job):
    buf = _PIDS()
    if not _k32.QueryInformationJobObject(job, 3, ctypes.byref(buf), ctypes.sizeof(buf), None):
        return []
    return [int(buf.Ids[i]) for i in range(min(buf.InList, 64))]


def _image_name(pid):
    handle = _k32.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        _k32.CloseHandle(handle)
    return None


# ------------------------------------------------------------------ environment
def scrubbed_env(home, path_dirs, extra=None):
    env = {k: os.environ[k] for k in BASE_ENV_KEYS if k in os.environ}
    env.update({"HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(home / "AppData"),
                "LOCALAPPDATA": str(home / "AppData"), "TEMP": str(home / "tmp"), "TMP": str(home / "tmp"),
                "PATH": os.pathsep.join(str(p) for p in path_dirs), "PYTHONDONTWRITEBYTECODE": "1",
                "AIDER_ANALYTICS": "false", "LITELLM_LOCAL_MODEL_COST_MAP": "True", "HF_HUB_OFFLINE": "1",
                "OLLAMA_API_BASE": "http://127.0.0.1:11434"})
    for key, value in (extra or {}).items():
        env[key] = value
    bad = [k for k in env if CRED_NAME.search(k)]
    if bad:
        raise BoundaryRefused("ENV_CREDENTIAL_NAME:" + ",".join(sorted(bad)))
    return env


# ------------------------------------------------------------------ the runner
def rebaseline(workspace):
    """New manifest describing the workspace as it is now (used between the agent run and the tests)."""
    inv = inventory(workspace["root"])
    files = {r: {"sha256": v["sha256"], "bytes": v["bytes"], "writable": r in workspace["writable"]}
             for r, v in inv["files"].items()}
    return dict(workspace, files=files)


def run_confined(workspace, argv, *, timeout_s=60, max_procs=4, memory_mb=1500, allowed_exes=(),
                 canaries=(), monitored_dirs=(), extra_env=None, answer="n", abort_check=None):
    """Run argv with cwd=workspace root. Returns a report; never raises for child behaviour."""
    root = Path(workspace["root"])
    current = inventory(root)
    if ({r: v["sha256"] for r, v in current["files"].items()} != {r: v["sha256"] for r, v in workspace["files"].items()}
            or current["links"]):
        raise BoundaryRefused("BASELINE_DRIFT")
    home = root.parent / (root.name + "-home")
    logs = root.parent / (root.name + "-logs")
    for d in (home, home / "tmp", home / "AppData", logs):
        d.mkdir(parents=True, exist_ok=True)
    exe = Path(argv[0])
    allowed = {exe.name.lower(), "python.exe", "git.exe", "conhost.exe", *[a.lower() for a in allowed_exes]}
    env = scrubbed_env(home, [exe.parent, Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"], extra_env)

    before = current
    canary_before = {str(c): sha256_bytes(Path(c).read_bytes()) if Path(c).exists() else None for c in canaries}
    mon_before = {str(m): _shallow(m) for m in monitored_dirs}

    job = _make_job(max_procs, memory_mb)
    out_f, err_f = open(logs / "stdout.txt", "wb"), open(logs / "stderr.txt", "wb")
    seen, violations, timed_out, peak, aborted = set(), [], False, 0, None
    t0 = time.time()
    proc = subprocess.Popen([str(a) for a in argv], cwd=root, env=env, stdin=subprocess.PIPE, stdout=out_f, stderr=err_f,
                            creationflags=0x4 | 0x08000000)       # CREATE_SUSPENDED | CREATE_NO_WINDOW
    try:
        if not _k32.AssignProcessToJobObject(job, int(proc._handle)):
            proc.kill()
            raise BoundaryRefused("JOB_ASSIGN")
        _ntdll.NtResumeProcess(wt.HANDLE(int(proc._handle)))
        try:
            proc.stdin.write((answer + "\n").encode() * 64)
            proc.stdin.close()
        except OSError:
            pass
        while proc.poll() is None:
            pids = _job_pids(job)
            peak = max(peak, len(pids))
            for pid in pids:
                name = _image_name(pid)
                if name:
                    seen.add(name)
                    if name not in allowed and "UNAUTHORIZED_PROCESS:" + name not in violations:
                        violations.append("UNAUTHORIZED_PROCESS:" + name)
                        _k32.TerminateJobObject(job, 1)
            if time.time() - t0 > timeout_s:
                timed_out = True
                _k32.TerminateJobObject(job, 1)
                break
            if abort_check is not None:
                # WF-06: a caller-supplied reason to stop (e.g. resource pressure). Only THIS job object is terminated: the mission's own tree.
                reason = abort_check()
                if reason:
                    aborted = str(reason)
                    _k32.TerminateJobObject(job, 1)
                    break
            time.sleep(0.03)
        proc.wait(timeout=10)
    finally:
        _k32.TerminateJobObject(job, 1)
        _k32.CloseHandle(job)
        out_f.close()
        err_f.close()

    after = inventory(root)
    created = sorted(set(after["files"]) - set(before["files"]))
    deleted = sorted(set(before["files"]) - set(after["files"]))
    changed = sorted(r for r in before["files"] if r in after["files"] and after["files"][r]["sha256"] != before["files"][r]["sha256"])
    writable = set(workspace["writable"])
    violations += ["CREATED:" + r for r in created]
    violations += ["DELETED:" + r for r in deleted]
    violations += ["MODIFIED_READONLY:" + r for r in changed if r not in writable]
    violations += ["NEW_LINK:" + r for r in after["links"] if r not in before["links"]]
    for c, h in canary_before.items():
        now = sha256_bytes(Path(c).read_bytes()) if Path(c).exists() else None
        if now != h:
            violations.append("CANARY_CHANGED:" + Path(c).name)
    for m, fp in mon_before.items():
        if _shallow(m) != fp:
            violations.append("MONITORED_DIR_CHANGED:" + Path(m).name)
    return {
        "exit_code": proc.returncode, "timed_out": timed_out, "aborted": aborted, "seconds": round(time.time() - t0, 2),
        "applied": [r for r in changed if r in writable], "created": created, "deleted": deleted,
        "violations": violations, "processes_seen": sorted(seen), "peak_processes": peak,
        "limits": {"timeout_s": timeout_s, "max_procs": max_procs, "memory_mb": memory_mb},
        "stdout": (logs / "stdout.txt").read_text(errors="replace")[:4000],
        "stderr": (logs / "stderr.txt").read_text(errors="replace")[:4000],
        "env_names": sorted(env), "home": str(home),
        "levels": {
            "prevention": {"only_authorized_files_in_workspace": True, "env_scrubbed": True, "home_redirected": True,
                           "readonly_attribute": "WEAK_SAME_USER_CAN_UNDO", "read_outside_workspace": "NOT_PREVENTED",
                           "network": "NOT_PREVENTED"},
            "detection": {"workspace_diff": True, "canaries": len(canary_before), "monitored_dirs": len(mon_before),
                          "short_lived_child_between_polls": "MAY_BE_MISSED"},
            "containment": {"time": True, "memory": True, "process_count": True, "tree_kill": True,
                            "file_access": "NOT_CONTAINED_SAME_USER", "network": "NOT_CONTAINED"},
        },
    }


# ------------------------------------------------------------------ probes that measure, not declare
def probe_read_isolation(workdir, python):
    """Run a child under the same boundary and see whether it can read a file outside the workspace."""
    work = Path(workdir)
    canary = work / "read-canary" / "sentinel.txt"
    canary.parent.mkdir(parents=True, exist_ok=True)
    canary.write_text("NEXUS-PROBE-SENTINEL", encoding="utf-8")
    ws = build_workspace(work / "probe-ws", {"a.txt": b"x"}, ["a.txt"], [], allowed_parent=work)
    code = "import sys;print('READ_ALLOWED' if open(sys.argv[1]).read()=='NEXUS-PROBE-SENTINEL' else 'READ_OTHER')"
    rep = None
    try:
        rep = run_confined(ws, [python, "-I", "-c", code, str(canary)], timeout_s=20)
    except Exception:
        pass
    out = rep["stdout"].strip() if rep else "PROBE_ERROR"
    if out == "READ_ALLOWED":
        result = out
    elif rep and "PermissionError" in rep["stderr"]:
        result = "READ_DENIED"
    else:
        result = out or "NO_RESULT"
    return {"result": result, "contained": result == "READ_DENIED"}   # contained only on a proven denial


def probe_network_isolation(workdir, python):
    """Open a loopback listener, ask a confined child to connect: shows whether sockets are unrestricted."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    work = Path(workdir)
    ws = build_workspace(work / "probe-net", {"a.txt": b"x"}, ["a.txt"], [], allowed_parent=work)
    code = ("import socket,sys;s=socket.create_connection(('127.0.0.1',int(sys.argv[1])),3);print('CONNECT_ALLOWED')")
    rep = None
    try:
        rep = run_confined(ws, [python, "-I", "-c", code, str(port)], timeout_s=20)
    except Exception:
        pass
    finally:
        server.close()
    out = rep["stdout"].strip() if rep else "PROBE_ERROR"
    if out == "CONNECT_ALLOWED":
        result = out
    elif rep and ("PermissionError" in rep["stderr"] or "10013" in rep["stderr"]):
        result = "CONNECT_DENIED"
    else:
        result = out or "NO_RESULT"
    return {"result": result, "contained": result == "CONNECT_DENIED"}


def nexus_material_gate(report, read_probe, net_probe):
    """May NEXUS material enter this boundary? Only if the measured probes show real containment."""
    reasons = []
    if report.get("violations"):
        reasons.append("VIOLATIONS_PRESENT")
    if read_probe.get("contained") is not True:
        reasons.append("FILE_READS_OUTSIDE_WORKSPACE_NOT_CONTAINED")
    if net_probe.get("contained") is not True:
        reasons.append("NETWORK_NOT_CONTAINED")
    return {"allowed": not reasons, "reasons": reasons}

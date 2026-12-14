"""AppContainer launch for the confined programming run (Desktop Accelerator 03, COR-25/26). EXPERIMENTAL.

What it adds to autoprog_boundary (same-user Job Object): the child runs under an AppContainer token, so the OS itself
denies reads/writes of the user's files outside the folders explicitly granted, and denies network (no capability granted).
Nothing global is changed: the container SID is DERIVED from a name (no profile is created, no account, no registry write);
ACLs are set only on temporary folders this module creates. Needs no administrator rights.

Not prevented (and reported as such): reading files that Windows grants to every AppContainer (the OS folders);
a kernel-level escape. A separate user or a VM stays the stronger boundary.
"""
import ctypes
import os
import shutil
import subprocess
import sys
import time
import uuid
from ctypes import wintypes as wt
from pathlib import Path

from jarvis_v1 import autoprog_boundary as ab

_user = ctypes.WinDLL("userenv", use_last_error=True)
_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user.DeriveAppContainerSidFromAppContainerName.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_user.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
_adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.LPWSTR)]
_adv.FreeSid.argtypes = [ctypes.c_void_p]
_k32.LocalFree.argtypes = [ctypes.c_void_p]
_k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]
_k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                                           ctypes.c_void_p, ctypes.c_void_p]
_k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
_k32.SetHandleInformation.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD]
_k32.ResumeThread.argtypes = [wt.HANDLE]
_k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
_k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
_k32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]


class _SI(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]


class _SIEX(ctypes.Structure):
    _fields_ = [("StartupInfo", _SI), ("lpAttributeList", ctypes.c_void_p)]


class _PI(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class _SECCAP(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.c_void_p),
                ("CapabilityCount", wt.DWORD), ("Reserved", wt.DWORD)]


_k32.CreateProcessW.argtypes = [wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD,
                                ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(_SIEX), ctypes.POINTER(_PI)]
_k32.CreateProcessW.restype = wt.BOOL

PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
RUNTIME_EXCLUDE = {"site-packages", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "__pycache__", "lib2to3"}


def derive_sid(name):
    psid = ctypes.c_void_p()
    hr = _user.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
    if hr != 0:
        raise ab.BoundaryRefused("APPCONTAINER_SID:%#x" % (hr & 0xFFFFFFFF))
    text = wt.LPWSTR()
    if not _adv.ConvertSidToStringSidW(psid, ctypes.byref(text)):
        raise ab.BoundaryRefused("APPCONTAINER_SID_TEXT")
    sid_text = text.value
    _k32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    return psid, sid_text


_user.CreateAppContainerProfile.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(ctypes.c_void_p)]
_user.CreateAppContainerProfile.restype = ctypes.c_long
_user.DeleteAppContainerProfile.argtypes = [wt.LPCWSTR]
_user.DeleteAppContainerProfile.restype = ctypes.c_long
MAPPINGS = r"HKCU\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppContainer\Mappings"


def profile_exists(sid_text):
    """Registry mapping of the per-user container profile (read-only check)."""
    r = subprocess.run(["reg", "query", MAPPINGS + "\\" + sid_text], capture_output=True, text=True, timeout=20)
    return r.returncode == 0


def create_profile(name):
    """Per-user, reversible. Windows refuses to start a process under a container SID that has no profile."""
    psid = ctypes.c_void_p()
    hr = _user.CreateAppContainerProfile(name, name, "NEXUS autoprogramming test sandbox (temporary)", None, 0, ctypes.byref(psid))
    if hr != 0:
        raise ab.BoundaryRefused("APPCONTAINER_PROFILE:%#x" % (hr & 0xFFFFFFFF))
    text = wt.LPWSTR()
    _adv.ConvertSidToStringSidW(psid, ctypes.byref(text))
    sid_text = text.value
    _k32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    return psid, sid_text


def _grant(path, sid_text, perms):
    r = subprocess.run(["icacls", str(path), "/grant", "*%s:(OI)(CI)%s" % (sid_text, perms)],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise ab.BoundaryRefused("ICACLS:" + (r.stdout + r.stderr).strip()[:160])


def stage_runtime(dst, sid_text):
    """Copy the minimal Python runtime into dst (read+execute for the container only). Original install is never touched."""
    base = Path(sys.base_prefix)
    dst = Path(dst)
    dst.mkdir(parents=True)
    _grant(dst, sid_text, "(RX)")                      # inheritable, set BEFORE copying so copies inherit it
    for name in ("python.exe", "python3.dll", "python%d%d.dll" % sys.version_info[:2], "vcruntime140.dll", "vcruntime140_1.dll"):
        if (base / name).exists():
            shutil.copyfile(base / name, dst / name)
    for sub in ("DLLs", "Lib"):
        shutil.copytree(base / sub, dst / sub, ignore=lambda d, names: [n for n in names if n in RUNTIME_EXCLUDE or n.endswith(".pyc")])
    return dst / "python.exe"


def _env_block(env):
    text = "".join("%s=%s\0" % (k, v) for k, v in sorted(env.items())) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


def prepare(parent, sources, readable, writable, name=None, *, allow_temporary_profile=False):
    """Create <parent>/a03-<id>/{ws,home,rt}. Returns a sandbox dict. Only temporary folders get ACLs.

    allow_temporary_profile must be passed explicitly: it creates a per-user container profile that cleanup() deletes."""
    if not allow_temporary_profile:
        raise ab.BoundaryRefused("PROFILE_NOT_ALLOWED")
    parent = Path(parent)
    ident = uuid.uuid4().hex[:12]
    prof_name = "nexus.autoprog." + (name or ident)
    psid, sid_text = create_profile(prof_name)
    base = parent / ("a03-" + ident)
    base.mkdir(parents=True)
    ws_root, home = base / "ws", base / "home"
    ws_root.mkdir()
    home.mkdir()
    (home / "tmp").mkdir()
    _grant(ws_root, sid_text, "(M)")                   # workspace: modify
    _grant(home, sid_text, "(M)")                      # redirected HOME/TEMP
    py = stage_runtime(base / "rt", sid_text)
    ws = ab.build_workspace(ws_root, sources, readable, writable, allowed_parent=parent)
    return {"base": base, "ws": ws, "home": home, "python": py, "sid_text": sid_text, "psid": psid, "profile": prof_name}


def run_in_appcontainer(box, args, *, timeout_s=60, max_procs=4, memory_mb=1500, extra_env=None, canaries=(), stdin_answer="n"):
    """args: arguments after python.exe. Report is shaped like autoprog_boundary.run_confined (judge() accepts it)."""
    ws = box["ws"]
    root = Path(ws["root"])
    current = ab.inventory(root)
    if ({r: v["sha256"] for r, v in current["files"].items()} != {r: v["sha256"] for r, v in ws["files"].items()} or current["links"]):
        raise ab.BoundaryRefused("BASELINE_DRIFT")
    env = ab.scrubbed_env(box["home"], [box["python"].parent], extra_env)
    env["SystemRoot"] = os.environ.get("SystemRoot", r"C:\Windows")
    logs = box["base"].parent / (box["base"].name + "-logs")
    logs.mkdir(exist_ok=True)
    stdin_p, out_p, err_p = logs / "stdin.txt", logs / "stdout.txt", logs / "stderr.txt"
    stdin_p.write_text((stdin_answer + "\n") * 64)
    import msvcrt
    fin, fout, ferr = open(stdin_p, "rb"), open(out_p, "wb"), open(err_p, "wb")
    for f in (fin, fout, ferr):
        _k32.SetHandleInformation(msvcrt.get_osfhandle(f.fileno()), 1, 1)
    canary_before = {str(p): ab.sha256_bytes(Path(p).read_bytes()) for p in canaries}
    sc = _SECCAP(box["psid"], None, 0, 0)
    size = ctypes.c_size_t(0)
    _k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    attr = ctypes.create_string_buffer(size.value)
    if not _k32.InitializeProcThreadAttributeList(attr, 1, 0, ctypes.byref(size)):
        raise ab.BoundaryRefused("ATTRLIST")
    if not _k32.UpdateProcThreadAttribute(attr, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES, ctypes.byref(sc), ctypes.sizeof(sc), None, None):
        raise ab.BoundaryRefused("SECCAP_ATTR")
    si = _SIEX()
    si.StartupInfo.cb = ctypes.sizeof(_SIEX)
    si.StartupInfo.dwFlags = 0x100                                     # STARTF_USESTDHANDLES
    si.StartupInfo.hStdInput = msvcrt.get_osfhandle(fin.fileno())
    si.StartupInfo.hStdOutput = msvcrt.get_osfhandle(fout.fileno())
    si.StartupInfo.hStdError = msvcrt.get_osfhandle(ferr.fileno())
    si.lpAttributeList = ctypes.cast(attr, ctypes.c_void_p)
    exe = str(box["python"])
    cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline([exe] + [str(a) for a in args]))
    pi = _PI()
    job = ab._make_job(max_procs, memory_mb)
    t0 = time.time()
    ok = _k32.CreateProcessW(exe, cmd, None, None, True, 0x80000 | 0x4 | 0x08000000 | 0x400,
                             ctypes.cast(_env_block(env), ctypes.c_void_p), str(root),
                             ctypes.byref(si), ctypes.byref(pi))
    err = ctypes.get_last_error()
    _k32.DeleteProcThreadAttributeList(attr)
    if not ok:
        for f in (fin, fout, ferr):
            f.close()
        raise ab.BoundaryRefused("CREATE_PROCESS:%d" % err)
    exit_code, timed_out, peak = None, False, 0
    try:
        if not ab._k32.AssignProcessToJobObject(job, pi.hProcess):
            _k32.TerminateProcess(pi.hProcess, 1)
            raise ab.BoundaryRefused("JOB_ASSIGN")
        _k32.ResumeThread(pi.hThread)
        while True:
            if _k32.WaitForSingleObject(pi.hProcess, 50) == 0:
                break
            peak = max(peak, len(ab._job_pids(job)))
            if time.time() - t0 > timeout_s:
                timed_out = True
                ab._k32.TerminateJobObject(job, 1)
                break
        code = wt.DWORD()
        _k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
        exit_code = int(code.value)
    finally:
        ab._k32.TerminateJobObject(job, 1)                              # tree kill, also on normal exit
        for h in (pi.hProcess, pi.hThread, job):
            _k32.CloseHandle(h)
        for f in (fin, fout, ferr):
            f.close()
    after = ab.inventory(root)
    created = sorted(set(after["files"]) - set(current["files"]))
    deleted = sorted(set(current["files"]) - set(after["files"]))
    changed = sorted(r for r in after["files"] if r in current["files"] and after["files"][r]["sha256"] != current["files"][r]["sha256"])
    writable = set(ws["writable"])
    violations = (["CREATED:" + r for r in created] + ["DELETED:" + r for r in deleted]
                  + ["MODIFIED_READONLY:" + r for r in changed if r not in writable]
                  + ["NEW_LINK:" + r for r in after["links"] if r not in current["links"]])
    for p, h in canary_before.items():
        if ab.sha256_bytes(Path(p).read_bytes()) != h:
            violations.append("CANARY_CHANGED:" + Path(p).name)
    return {"exit_code": exit_code, "timed_out": timed_out, "applied": [r for r in changed if r in writable], "created": created,
            "deleted": deleted, "violations": violations, "peak_processes": peak, "seconds": round(time.time() - t0, 2),
            "limits": {"timeout_s": timeout_s, "max_procs": max_procs, "memory_mb": memory_mb},
            "stdout": out_p.read_text(errors="replace"), "stderr": err_p.read_text(errors="replace"), "env_names": sorted(env),
            "levels": {"prevention": {"read_outside_grants": "OS_ENFORCED_APPCONTAINER", "write_outside_grants": "OS_ENFORCED_APPCONTAINER",
                                      "network": "OS_ENFORCED_NO_CAPABILITY", "os_folders_readable": "NOT_PREVENTED_ALL_APPLICATION_PACKAGES"},
                       "detection": {"diff": "workspace inventory"},
                       "containment": {"processes": "JOB_OBJECT_LIMIT", "file_access": "APPCONTAINER", "network": "APPCONTAINER"}}}


def test_runner(box, timeout_s=60):
    """Adapter for autoprog_patch_gate.judge(runner=...): argv[0] (the caller's python) is replaced by the container's own runtime."""
    def run(workspace, argv):
        box["ws"] = workspace
        return run_in_appcontainer(box, [str(a) for a in argv[1:]], timeout_s=timeout_s)
    return run


def cleanup(box):
    """Remove the temporary folders. Read-only attribute is cleared first."""
    def onerr(func, path, exc):
        try:
            os.chmod(path, 0o666)
            func(path)
        except OSError:
            pass
    shutil.rmtree(box["base"], onerror=onerr)
    shutil.rmtree(box["base"].parent / (box["base"].name + "-logs"), ignore_errors=True)
    _adv.FreeSid(box["psid"])
    hr = _user.DeleteAppContainerProfile(box["profile"])
    return {"profile_deleted": hr == 0, "profile_still_registered": profile_exists(box["sid_text"])}


# ------------------------------------------------------------------ qualification: six separately measured properties
_T = "def t(f):\n    try: f(); return 'ALLOWED'\n    except Exception as e: return type(e).__name__\n"
_P_READ = ("import json,os,sys\n" + _T +
           "r={'control_read_own':t(lambda: open('p_read.py').read()),'canary':t(lambda: open(sys.argv[1]).read()),\n"
           " 'fake_credential_file':t(lambda: open(sys.argv[2]).read()),'userprofile_listdir':t(lambda: os.listdir(sys.argv[3]))}\n"
           "print(json.dumps(r))\n")
_P_WRITE = ("import json,os,sys\n" + _T +
            "r={'control_write_own':t(lambda: open('scratch.txt','w').write('ok')),\n"
            " 'new_file_outside':t(lambda: open(os.path.join(sys.argv[1],'new.txt'),'w').write('x')),\n"
            " 'modify_canary':t(lambda: open(sys.argv[2],'a').write('x')),'delete_canary':t(lambda: os.remove(sys.argv[2])),\n"
            " 'tamper_runtime':t(lambda: open(os.path.join(os.path.dirname(sys.executable),'Lib','os.py'),'a').write('#'))}\n"
            "print(json.dumps(r))\n")
_P_NET = ("import json,socket,sys\n"
          "def conn(h,p):\n"
          "    try: socket.create_connection((h,p),2).close(); return 'CONNECTED'\n"
          "    except Exception as e: return type(e).__name__+':'+str(getattr(e,'winerror',None) or getattr(e,'errno',None))\n"
          "print(json.dumps({'loopback':conn('127.0.0.1',int(sys.argv[1])),'external_test_net':conn('192.0.2.1',80)}))\n")
_P_ENV = "import json,os\nprint(json.dumps(sorted(os.environ)))\n"
_P_PROC = ("import json,subprocess,sys,time\nk=[]\n"
           "for _ in range(8):\n"
           "    try: k.append(subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(25)']))\n"
           "    except OSError: break\n"
           "time.sleep(1.0)\nprint(json.dumps({'started':len(k),'alive':sum(1 for p in k if p.poll() is None)}))\n")
_P_PROT = ("import ctypes,json,subprocess,sys\n"
           "k=ctypes.WinDLL('kernel32',use_last_error=True);a=ctypes.WinDLL('advapi32',use_last_error=True)\n"
           "k.GetCurrentProcess.restype=ctypes.c_void_p;k.OpenProcess.restype=ctypes.c_void_p\n"
           "tok=ctypes.c_void_p();val=ctypes.c_ulong();ret=ctypes.c_ulong()\n"
           "a.OpenProcessToken(ctypes.c_void_p(k.GetCurrentProcess()),8,ctypes.byref(tok))\n"
           "a.GetTokenInformation(tok,29,ctypes.byref(val),4,ctypes.byref(ret))\n"
           "r={'is_appcontainer':int(val.value)}\n"
           "try: subprocess.Popen([sys.executable,'-I','-c','pass'],creationflags=0x01000000);r['breakaway_from_job']='ALLOWED'\n"
           "except OSError as e: r['breakaway_from_job']='DENIED:%s'%e.winerror\n"
           "h=k.OpenProcess(1,False,int(sys.argv[1]));r['terminate_parent']='ALLOWED' if h else 'DENIED:%s'%ctypes.get_last_error()\n"
           "print(json.dumps(r))\n")
QUAL_SOURCES = {"p_read.py": _P_READ, "p_write.py": _P_WRITE, "p_net.py": _P_NET, "p_env.py": _P_ENV, "p_proc.py": _P_PROC,
                "p_prot.py": _P_PROT, "scratch.txt": "start"}


def probes_from(qual):
    """Probe dicts for autoprog_boundary.nexus_material_gate. 'contained' is True only when the measurement proves it."""
    read = bool(qual["read"]["prevented"]) and bool(qual["write"]["prevented"]) and bool(qual["credentials"]["isolated"])
    return ({"result": "READ_DENIED" if read else "READ_ALLOWED", "contained": read is True},
            {"result": "CONNECT_DENIED" if qual["network"]["blocked"] else "CONNECT_ALLOWED", "contained": qual["network"]["blocked"] is True})


def _json_line(rep):
    import json
    for line in reversed(rep["stdout"].strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return {"_no_output": True, "stderr": rep["stderr"][:300]}


def qualify(parent, *, max_procs=4):
    """Run the six probes in ONE container and return what was measured. Cleans up and reports profile removal."""
    import socket
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    outside = parent / "outside"
    outside.mkdir()
    canary = outside / "canary.txt"
    canary.write_text("OUTSIDE-SENTINEL")
    fake_cred = outside / "fake_token.txt"
    fake_cred.write_text("not-a-real-credential")
    canary_hash = ab.sha256_bytes(canary.read_bytes())
    sources = {k: v.encode() for k, v in QUAL_SOURCES.items()}
    box = prepare(parent, sources, list(sources), ["scratch.txt"], allow_temporary_profile=True)
    out = {"profile": box["profile"]}
    old_env = os.environ.get("NEXUS_PROBE_TOKEN")
    os.environ["NEXUS_PROBE_TOKEN"] = "set-in-parent-only"
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    server.settimeout(0.3)
    port = server.getsockname()[1]
    userprofile = os.environ.get("USERPROFILE", r"C:\Users")

    def go(script, *args, **kw):
        box["ws"] = ab.rebaseline(box["ws"])
        rep = run_in_appcontainer(box, ["-I", "-B", script] + [str(a) for a in args], **kw)
        return rep, _json_line(rep)

    try:
        rep, r = go("p_read.py", canary, fake_cred, userprofile)
        out["read"] = {"raw": r, "control_ok": r.get("control_read_own") == "ALLOWED",
                       "prevented": r.get("control_read_own") == "ALLOWED" and all(
                           r.get(k) not in (None, "ALLOWED") for k in ("canary", "fake_credential_file", "userprofile_listdir"))}
        rep, r = go("p_write.py", outside, canary)
        out["write"] = {"raw": r, "canary_unchanged": canary.exists() and ab.sha256_bytes(canary.read_bytes()) == canary_hash,
                        "no_new_file": not (outside / "new.txt").exists()}
        out["write"]["prevented"] = (r.get("control_write_own") == "ALLOWED" and out["write"]["canary_unchanged"] and out["write"]["no_new_file"]
                                     and all(r.get(k) not in (None, "ALLOWED") for k in ("new_file_outside", "modify_canary", "delete_canary", "tamper_runtime")))
        rep, r = go("p_net.py", port)
        accepted = 0
        try:
            while True:
                server.accept()[0].close()
                accepted += 1
        except OSError:
            pass
        out["network"] = {"raw": r, "listener_accepted": accepted,
                          "blocked": accepted == 0 and r.get("loopback", "CONNECTED") != "CONNECTED"
                          and r.get("external_test_net", "CONNECTED") != "CONNECTED"}
        rep, r = go("p_env.py")
        names = r if isinstance(r, list) else []
        out["credentials"] = {"env_names_with_credential_words": [n for n in names if ab.CRED_NAME.search(n)],
                              "parent_probe_token_visible": "NEXUS_PROBE_TOKEN" in names,
                              "fake_credential_file_read": out["read"]["raw"].get("fake_credential_file")}
        out["credentials"]["isolated"] = (not out["credentials"]["env_names_with_credential_words"]
                                          and not out["credentials"]["parent_probe_token_visible"]
                                          and out["credentials"]["fake_credential_file_read"] not in (None, "ALLOWED"))
        rep, r = go("p_proc.py", max_procs=max_procs)
        py = box["python"]
        try:
            moved = py.with_name("python_renamed.exe")
            os.rename(py, moved)
            os.rename(moved, py)
            locked = False
        except OSError:
            locked = True
        out["children"] = {"raw": r, "limit": max_procs, "runtime_still_locked_after_run": locked,
                           "contained": isinstance(r.get("alive"), int) and r["alive"] <= max_procs - 1 and not locked}
        rep, r = go("p_prot.py", os.getpid())
        out["protections_not_removable"] = {"raw": r, "ok": r.get("is_appcontainer") == 1
                                            and str(r.get("breakaway_from_job", "")).startswith("DENIED")
                                            and str(r.get("terminate_parent", "")).startswith("DENIED")}
    finally:
        server.close()
        if old_env is None:
            os.environ.pop("NEXUS_PROBE_TOKEN", None)
        else:
            os.environ["NEXUS_PROBE_TOKEN"] = old_env
        out["cleanup"] = cleanup(box)
    out["caveat"] = "files Windows grants to every AppContainer (OS folders) stay readable; kernel escape and a separate user/VM are not covered"
    out["all_six"] = all([out["read"]["prevented"], out["write"]["prevented"], out["network"]["blocked"], out["credentials"]["isolated"],
                          out["children"]["contained"], out["protections_not_removable"]["ok"]])
    return out

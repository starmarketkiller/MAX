"""Real PC and service status (Windows, ctypes, no extra packages). Read-only."""
import ctypes
import json
import os
import shutil
import socket
import time
import urllib.request

from . import common


class _MEM(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def _cpu_percent(sample_s=0.25):
    if os.name != "nt":
        return None
    ft = ctypes.c_ulonglong
    i1, k1, u1, i2, k2, u2 = ft(), ft(), ft(), ft(), ft(), ft()
    k32 = ctypes.windll.kernel32
    k32.GetSystemTimes(ctypes.byref(i1), ctypes.byref(k1), ctypes.byref(u1))
    time.sleep(sample_s)
    k32.GetSystemTimes(ctypes.byref(i2), ctypes.byref(k2), ctypes.byref(u2))
    idle = i2.value - i1.value
    total = (k2.value - k1.value) + (u2.value - u1.value)
    return round(100.0 * (total - idle) / total, 1) if total else None


def _get_json(url, timeout=2.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "null")
    except Exception as e:  # noqa: BLE001
        return None, {"error": type(e).__name__}


def pc():
    out = {"host": socket.gethostname(), "at": common.now_iso()}
    if os.name == "nt":
        m = _MEM()
        m.dwLength = ctypes.sizeof(_MEM)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        out.update({"ram_total": m.ullTotalPhys, "ram_free": m.ullAvailPhys, "ram_load_pct": m.dwMemoryLoad,
                    "uptime_s": ctypes.windll.kernel32.GetTickCount64() // 1000})
    du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/")
    out.update({"disk_total": du.total, "disk_free": du.free, "cpu_pct": _cpu_percent()})
    return out


def services():
    s = {}
    code, tags = _get_json("http://127.0.0.1:11434/api/tags")
    _, ps = _get_json("http://127.0.0.1:11434/api/ps")
    s["ollama"] = {"up": code == 200, "installed": [m.get("name") for m in (tags or {}).get("models", [])] if code == 200 else [],
                   "resident": [m.get("name") for m in (ps or {}).get("models", [])] if isinstance(ps, dict) else []}
    code, h = _get_json("http://127.0.0.1:8765/v1/jarvis/health")
    s["gateway_desktop"] = {"up": code == 200, "detail": h if code == 200 else None}
    st = common.read_json(common.state_dir() / "loop_status.json", {})
    s["loop"] = {"running": bool(st.get("running")), "current": st.get("current"), "since": st.get("since"), "until": st.get("until"),
                 "stop_flag": common.stop_requested()}
    q = common.read_json(common.state_dir() / "confinement_qualification.json", {})
    s["confinement"] = {"qualified": bool(q.get("all_six")), "measured_at": q.get("measured_at")}
    return s

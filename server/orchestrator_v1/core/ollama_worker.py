#!/usr/bin/env python3
"""NEXUS Orchestrator V1 Core - Ollama Local Worker (Fase 5 del task, TIER 1/2).

Vincoli imposti per costruzione (non opzionali, non bypassabili da un
parametro a caso):
- localhost only (127.0.0.1:11434 hardcoded, mai un host arbitrario);
- timeout delimitato (default 180s, configurabile per task piu' pesanti);
- un solo retry (applicato dal Router/retry_escalation, NON qui - questo
  modulo esegue UN tentativo, non decide se ritentare);
- structured JSON via format:json quando il chiamante lo richiede
  (affidabilita' dimostrata nel bake-off: raw_valid+extracted_valid sempre
  True con format:json, meno affidabile col prompt grezzo);
- un solo modello residente in RAM: _ensure_only_this_model_loaded() scarica
  ogni altro modello prima di chiamare - stesso fix OOM scoperto durante il
  bake-off (2 modelli residenti insieme hanno esaurito la RAM);
- nessun fallback cloud automatico (se Ollama non risponde, il chiamante
  riceve un errore esplicito, mai un tentativo silenzioso su un provider
  premium)."""
import ctypes
import json
import os
import time

import requests

try:  # lease di risorse (MASTER-UNIFICATION-01): importabile sia come pacchetto sia da percorso diretto
    from . import resource_lease
except ImportError:  # pragma: no cover
    import resource_lease

OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434
OLLAMA_BASE = f"http://{OLLAMA_HOST}:{OLLAMA_PORT}"
DEFAULT_MODEL = "ministral-3:3b"  # selezionato nel Local Model Bake-Off V1 - vedi
                                 # bakeoff_final_report_v1.json, decisione
                                 # LOCAL_MODEL_SELECTION_VALIDATED
PROBE_MODEL_ENV = "NEXUS_PROBE_LOCAL_MODEL"
KNOWN_MODELS = ["qwen2.5:3b-instruct", "qwen2.5:7b-instruct", "qwen3:4b", "ministral-3:3b",
               "gemma3:4b"]


# --- Resource admission (WF-04 / Mission 4) -------------------------------------------------------
# One choke point for every caller of call_local_model. The canonical lease (resource_lease) stays the
# only governor; this adds what it never checked: who is resident, and whether the RAM is there.
AUTHORIZED_RESIDENTS_ENV = "NEXUS_AUTHORIZED_RESIDENT_MODELS"   # comma list, set by the party that loaded them
# Measured admission gate of the original cognitive window (jarvis_v1.cognitive_window.NEED_GB). No generic
# fallback: a model without a recorded requirement is refused, never admitted on a guess.
MODEL_NEED_GB = {"ministral-3:3b": 6.95}
# MINIMUM-AUTONOMY-01: requirements MEASURED on this PC at num_ctx<=4096 (evidence/model_measurement_20261220.json:
# free-RAM drop when loaded + 1.5 GB margin). Used ONLY when the caller asks for num_ctx<=4096; the table above
# keeps governing every other call. A model absent from both tables is still refused.
MODEL_NEED_GB_CTX4096 = {"qwen2.5:3b-instruct": 3.5, "ministral-3:3b": 4.7, "gemma3:4b": 4.9}
_LOADED_BY_US = set()    # models this process loaded: the only ones it may ever unload


def free_ram_gb():
    try:
        class Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        status = Status()
        status.dwLength = ctypes.sizeof(Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return round(status.ullAvailPhys / (1024 ** 3), 3)
    except Exception:  # noqa: BLE001
        return None


def resident_models(timeout=3):
    """(names, error) from /api/ps. A failure is not an empty list."""
    try:
        response = requests.get(f"{OLLAMA_BASE}/api/ps", timeout=timeout)
        if response.status_code != 200:
            return None, f"OLLAMA_PS_HTTP_{response.status_code}"
        rows = response.json().get("models")
    except Exception as exc:  # noqa: BLE001
        return None, f"OLLAMA_PS_UNAVAILABLE: {type(exc).__name__}"
    if not isinstance(rows, list):
        return None, "OLLAMA_PS_NOT_A_LIST"
    return [r["name"] for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)], None


def authorized_residents():
    named = {n.strip() for n in os.environ.get(AUTHORIZED_RESIDENTS_ENV, "").split(",") if n.strip()}
    return set(_LOADED_BY_US) | named


def model_admission(model, *, residents=None, free_gb=None, num_ctx=None):
    """(allowed, reason). Lease first, then resident state, then RAM. Never unloads, never waits.

    The model already resident is admitted without RAM (nothing to load). A resident that is not ours and
    not named as authorized is EXTERNAL: it is never unloaded, it is only reported when it is the reason
    the RAM is short. Every uncertainty is a denial with a distinct reason."""
    allowed, reason = resource_lease.model_load_allowed()
    if not allowed:
        return False, reason
    if residents is None:
        residents, error = resident_models()
        if error:
            return False, "RESOURCE_STATE_UNREADABLE_" + error
    if model in residents:
        return True, "RESIDENT_TARGET"      # admitted without RAM (nothing to load); WF-06: concurrent USE is serialised by model_use(), not here
    need = MODEL_NEED_GB.get(model)
    if num_ctx is not None and num_ctx <= 4096 and model in MODEL_NEED_GB_CTX4096:
        need = MODEL_NEED_GB_CTX4096[model]
    if need is None:
        return False, f"RESOURCE_RAM_REQUIREMENT_UNKNOWN_{model}"
    free = free_ram_gb() if free_gb is None else free_gb
    if free is None:
        return False, "RESOURCE_RAM_UNMEASURABLE"
    if free < need:
        external = sorted(set(residents) - authorized_residents())
        own = sorted(set(residents) & authorized_residents())
        who = (f"_EXTERNAL_RESIDENT_{','.join(external)}" if external else "") + \
              (f"_OWN_RESIDENT_{','.join(own)}" if own else "")
        return False, f"RESOURCE_RAM_INSUFFICIENT_{free}GB_NEED_{need}GB{who}"
    return True, "ADMITTED"


def is_admission_denial(reason):
    return str(reason or "").startswith(("RESOURCE_RAM_", "RESOURCE_STATE_UNREADABLE_", "RESOURCE_MODEL_IN_USE_"))


def _unload_other_models(keep_model):
    """Unload only models THIS process loaded. A model loaded by another agent is never touched."""
    for m in sorted(_LOADED_BY_US):
        if m == keep_model:
            continue
        try:
            requests.post(f"{OLLAMA_BASE}/api/generate", json={"model": m, "keep_alive": 0}, timeout=15)
            _LOADED_BY_US.discard(m)
        except Exception:  # noqa: BLE001 - best-effort
            pass


DEFAULT_KEEP_ALIVE = os.environ.get("NEXUS_OLLAMA_KEEP_ALIVE", "5m")   # finito (PC-OPT-01): mai residente a tempo indeterminato


def release_model(model):
    """Scarico controllato di UN modello (keep_alive 0). Best-effort, esito esplicito."""
    try:
        r = requests.post(f"{OLLAMA_BASE}/api/generate", json={"model": model, "keep_alive": 0}, timeout=15)
        if r.status_code < 400:
            _LOADED_BY_US.discard(model)
        return {"released": r.status_code < 400, "model": model}
    except Exception as exc:  # noqa: BLE001
        return {"released": False, "model": model, "error": type(exc).__name__}


def resolve_model(configured):
    """Return the configured model unless a probe explicitly names another known one.

    An unset NEXUS_PROBE_LOCAL_MODEL preserves the caller value, which on the
    canonical path is ministral-3:3b. A set value outside KNOWN_MODELS fails
    closed and is never replaced with a different installed model.
    """
    override = os.environ.get(PROBE_MODEL_ENV, "").strip()
    if not override:
        return configured, None
    if override not in KNOWN_MODELS:
        return None, (f"{PROBE_MODEL_ENV}={override} is not in KNOWN_MODELS; "
                      "the configured model was not replaced")
    return override, None


def list_installed_models(timeout=5):
    """Read /api/tags. A failure is not an empty installation list."""
    try:
        response = requests.get(f"{OLLAMA_BASE}/api/tags", timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return None, f"OLLAMA_UNREACHABLE: {exc}"
    if response.status_code != 200:
        return None, f"OLLAMA_TAGS_HTTP_{response.status_code}"
    try:
        rows = response.json().get("models") or []
    except ValueError:
        return None, "OLLAMA_TAGS_NOT_JSON"
    names = [row.get("name") for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)]
    return names, None


def model_is_installed(model, names):
    return any(name == model or name.startswith(model + ":") for name in names)


def call_local_model(prompt, model=DEFAULT_MODEL, num_ctx=8192, timeout=180, json_mode=False,
                     ensure_single_resident=True, keep_alive=None, temperature=None,
                     num_predict=None, think=None):
    """Un SINGOLO tentativo (nessun retry qui - vedi core/retry_escalation.py).
    Ritorna sempre un dict, mai solleva un'eccezione di rete non gestita
    (un timeout/errore di connessione e' un ESITO, non un crash del
    chiamante - stessa lezione appresa e corretta nel pilot v2 della fase
    precedente).

    A model that is not already installed returns MODEL_NOT_INSTALLED before
    /api/generate. Nothing in this function downloads or substitutes a model.
    """
    allowed, lease_reason = model_admission(model, num_ctx=num_ctx)
    if not allowed:
        # Lease held, RAM short, requirement unknown or state unreadable: no call to Ollama, so no (re)load.
        return {"success": False, "response_text": None, "error": lease_reason,
               "wall_seconds": 0, "model": model}
    names, listing_error = list_installed_models(timeout=min(5, max(1, int(timeout or 1))))
    if listing_error:
        return {"success": False, "response_text": None, "error": listing_error,
               "wall_seconds": 0, "model": model}
    if not model_is_installed(model, names):
        return {"success": False, "response_text": None,
               "error": f"MODEL_NOT_INSTALLED: {model}", "wall_seconds": 0, "model": model}
    if ensure_single_resident:
        _unload_other_models(model)

    options = {"num_ctx": num_ctx}
    if temperature is not None:
        options["temperature"] = temperature
    if num_predict is not None:
        options["num_predict"] = num_predict
    payload = {"model": model, "prompt": prompt, "stream": False,
               "keep_alive": DEFAULT_KEEP_ALIVE if keep_alive is None else keep_alive,
               "options": options}
    if think is not None:
        payload["think"] = think
    if json_mode:
        payload["format"] = "json"

    t0 = time.time()
    try:
        with model_use(model):
            resp = requests.post(f"{OLLAMA_BASE}/api/generate", json=payload, timeout=timeout)
        wall = time.time() - t0
        data = resp.json()
    except ModelInUse as busy:
        return {"success": False, "response_text": None, "error": busy.reason, "wall_seconds": 0, "model": model}
    except Exception as e:  # noqa: BLE001
        return {"success": False, "response_text": None, "error": str(e),
               "wall_seconds": round(time.time() - t0, 2), "model": model}
    if resp.status_code >= 400 or data.get("error"):
        return {"success": False, "response_text": None,
               "error": str(data.get("error") or f"OLLAMA_HTTP_{resp.status_code}"),
               "wall_seconds": round(wall, 2), "model": model}

    if resp.status_code >= 400 or data.get("error"):
        return {"success": False, "response_text": None,
               "error": data.get("error") or f"HTTP_{resp.status_code}",
               "wall_seconds": round(wall, 2), "model": model}
    _LOADED_BY_US.add(model)
    eval_count = data.get("eval_count")
    eval_duration_ns = data.get("eval_duration")
    tps = (eval_count / (eval_duration_ns / 1e9)) if eval_count and eval_duration_ns else None

    return {"success": True, "response_text": data.get("response", ""), "error": None,
           "wall_seconds": round(wall, 2), "model": model,
           "tokens_per_second": round(tps, 2) if tps else None,
           "eval_count": eval_count,
           "prompt_eval_count": data.get("prompt_eval_count")}


def is_ollama_reachable(timeout=5):
    try:
        r = requests.get(f"{OLLAMA_BASE}/api/version", timeout=timeout)
        return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def try_parse_json(text):
    """Stessa logica gia' validata in build_model_benchmark.py -
    raw-parse-poi-estrazione-{...}."""
    raw = (text or "").strip()
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except (json.JSONDecodeError, ValueError):
            pass
    return None


# ---- WF-06 / RESOURCE STABILITY: monitoring DURING a mission -------------------------------------------------------------------------------------
# Parameters, not truths. WARN is the existing post-load floor of the cognitive window. CRITICAL is a conservative proposal below the lowest HEALTHY sample
# ever recorded in a real run (4.31 GiB). Neither is calibrated against the external process reaper that ended WF-05's real run: its trigger is UNKNOWN,
# so this governor leaves a trace and stops ITS OWN mission early; it cannot promise to prevent a kill whose cause it cannot observe.
PRESSURE_WARN_GB = 4.0
PRESSURE_CRITICAL_GB = 3.5
CRITICAL_CONSECUTIVE = 2
UNMEASURABLE_CONSECUTIVE = 6      # ~3 s at the default 0.5 s interval: a heavy mission that cannot be supervised is stopped (it is a WAIT, resumable)


def pressure_level(free_gb, *, warn=PRESSURE_WARN_GB, critical=PRESSURE_CRITICAL_GB):
    if free_gb is None:
        return "UNKNOWN"
    return "CRITICAL" if free_gb < critical else ("WARN" if free_gb < warn else "OK")


class MissionWatchdog:
    """Samples physical free RAM while ONE mission runs and writes every sample to an append-only JSONL, flushed and fsynced, so a killed process still
    leaves its trace (the WF-05 run lost its RAM samples because they lived only in memory until the end). After `consecutive` CRITICAL samples it
    sets `breach`; whoever runs the mission polls it and stops ONLY the mission's own processes. It never touches other processes, other agents' models
    or the owner's applications. UNKNOWN (unmeasurable) is recorded, never a breach: no guess."""

    def __init__(self, trace_path, *, mission_id, interval_s=0.5, free_fn=None, warn_gb=PRESSURE_WARN_GB, critical_gb=PRESSURE_CRITICAL_GB,
                 consecutive=CRITICAL_CONSECUTIVE, clock=time.time, unmeasurable_consecutive=UNMEASURABLE_CONSECUTIVE):
        self.trace_path, self.mission_id, self.interval_s = str(trace_path), mission_id, interval_s
        self.free_fn, self.warn_gb, self.critical_gb, self.consecutive, self.clock = free_fn or free_ram_gb, warn_gb, critical_gb, consecutive, clock
        self.breach, self.samples, self.min_free, self._run, self._crit, self._thread = None, 0, None, False, 0, None
        self.unmeasurable_consecutive, self._unk = unmeasurable_consecutive, 0
        os.makedirs(os.path.dirname(os.path.abspath(self.trace_path)), exist_ok=True)

    def _write(self, row):
        with open(self.trace_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def sample_once(self):
        free = self.free_fn()
        level = pressure_level(free, warn=self.warn_gb, critical=self.critical_gb)
        self.samples += 1
        if free is not None and (self.min_free is None or free < self.min_free):
            self.min_free = free
        self._crit = self._crit + 1 if level == "CRITICAL" else 0
        self._unk = self._unk + 1 if level == "UNKNOWN" else 0
        row = {"t": round(self.clock(), 3), "mission": self.mission_id, "free_gb": free, "level": level}
        if self.breach is None and self._crit >= self.consecutive:
            self.breach = f"RESOURCE_RAM_PRESSURE_ABORT_{free}GB"
            row["breach"] = self.breach
        if self.breach is None and self._unk >= self.unmeasurable_consecutive:
            # Conservative policy (WF-06 item 3): memory that cannot be measured for a sustained stretch is not "fine". The mission cannot be supervised,
            # so it stops (own tree only, as a WAIT). A few unreadable samples are only recorded; one readable sample resets the count.
            self.breach = "RESOURCE_RAM_UNMEASURABLE_ABORT"
            row["breach"] = self.breach
        self._write(row)
        return row

    def _loop(self):
        while self._run:
            self.sample_once()
            time.sleep(self.interval_s)

    def start(self):
        import threading
        self._run = True
        self.sample_once()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._run = False
        if self._thread is not None:
            self._thread.join(timeout=max(2.0, self.interval_s * 4))
        return self.summary()

    def summary(self):
        return {"trace": self.trace_path, "samples": self.samples, "min_free_gb": self.min_free, "breach": self.breach,
                "warn_gb": self.warn_gb, "critical_gb": self.critical_gb, "consecutive": self.consecutive}


# ---- WF-06 / item 2: the lease of a model that is IN USE (resident or not) -------------------------------------------------------------------------
# model_admission() answers "may a model be LOADED now"; it never knew who is USING a resident one. Two NEXUS callers on the same resident model
# are now serialised by the existing IdentityLock primitive, one lock per model (no second lease system, no registry). It cannot see clients of
# Ollama that do not go through NEXUS: those are reported by resident_models() and never touched.
class ModelInUse(Exception):
    def __init__(self, model, holder=None):
        self.model, self.holder = model, holder
        super().__init__(f"RESOURCE_MODEL_IN_USE_{model}")

    @property
    def reason(self):
        return f"RESOURCE_MODEL_IN_USE_{self.model}"


def model_use_path(model):
    import re
    import tempfile
    directory = os.environ.get("NEXUS_MODEL_USE_DIR") or tempfile.gettempdir()
    return os.path.join(directory, "nexus_model_use_" + re.sub(r"[^A-Za-z0-9_.-]", "_", str(model)) + ".lock")


class model_use:
    """`with model_use(model):` -> exclusive USE of one model among NEXUS callers; raises ModelInUse (a WAIT, see is_admission_denial) if another holds it.
    The lock is released at exit and, if the holder dies, recovered by IdentityLock only when the owner is confirmed dead (never on age alone)."""

    def __init__(self, model, timeout=0.25):
        from .identity_lock import IdentityLock
        self.model, self._lock = model, IdentityLock(model_use_path(model), timeout=timeout, label="model-use")

    def __enter__(self):
        try:
            self._lock.__enter__()
        except TimeoutError as exc:
            raise ModelInUse(self.model) from exc
        return self

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)

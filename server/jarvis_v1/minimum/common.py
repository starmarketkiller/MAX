"""Shared paths, atomic persistence and time helpers. State lives OUTSIDE every repository."""
import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[2]
CANDIDATE_ROOT = SERVER_DIR.parent
PACKAGE_DIR = Path(__file__).resolve().parent


def state_dir():
    base = os.environ.get("NEXUS_MIN_STATE") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "NEXUS", "minimum_autonomy")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def atomic_write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def append_jsonl(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        out.append({"_corrupt_line": line[:200]})
    except OSError:
        pass
    return out


def stop_requested():
    return (state_dir() / "STOP").exists()


class Stopped(Exception):
    """Raised at a step boundary when the owner STOP flag is present."""


def monotonic_ms(t0):
    return int((time.monotonic() - t0) * 1000)

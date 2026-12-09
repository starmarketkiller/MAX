#!/usr/bin/env python3
"""NEXUS TASK #0010 - metriche append-only (stessa disciplina del ledger/
learning_telemetry): PREMIUM_CALLS_AVOIDED, FREE_WORKER_TASKS_COMPLETED,
LOCAL_WORKER_TASKS_COMPLETED. Mai un contatore in-memory che si perde fra
processi diversi."""
import json
import os
from datetime import datetime, timezone

_RUNTIME_STATE_DIR = os.path.join(os.path.dirname(__file__), "runtime_state")
DEFAULT_PATH = os.path.join(_RUNTIME_STATE_DIR, "free_coding_worker_metrics_v1.jsonl")

METRIC_NAMES = ("PREMIUM_CALLS_AVOIDED", "FREE_WORKER_TASKS_COMPLETED",
               "LOCAL_WORKER_TASKS_COMPLETED")


def record_metric(name, task_id, *, path=None, extra=None):
    if name not in METRIC_NAMES:
        raise AssertionError(f"metrica sconosciuta: {name} (ammesse: {METRIC_NAMES})")
    path = path or DEFAULT_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    entry = {"metric": name, "task_id": task_id,
            "recorded_at": datetime.now(timezone.utc).isoformat(), **(extra or {})}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_metrics(path=None):
    path = path or DEFAULT_PATH
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def summarize(path=None):
    entries = read_metrics(path)
    counts = {name: 0 for name in METRIC_NAMES}
    for entry in entries:
        if entry.get("metric") in counts:
            counts[entry["metric"]] += 1
    return counts

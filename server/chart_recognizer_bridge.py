"""Transport adaptation only. Both existing recognizers run on the SAME closed M1 prefix."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DEFAULT_LOCK = HERE / "chart_recognizer_lock.json"
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440, "W1": 10080, "MN1": 43200}
DS = "SYNTHETIC-CLAUDE-MG02"


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)


def call_worker(request, lock=DEFAULT_LOCK):
    p = subprocess.run([sys.executable, "-B", "-I", str(HERE / "chart_recognizer_worker.py"), str(lock)],
                       input=canonical(request), capture_output=True, text=True, encoding="utf-8", timeout=25,
                       cwd=HERE)
    try:
        value = json.loads(p.stdout)
    except (ValueError, TypeError):
        raise ValueError("PRODUCER_UNAVAILABLE") from None
    if p.returncode or "error" in value:
        raise ValueError(value.get("error", "PRODUCER_UNAVAILABLE"))
    return value


def closed_bars(m1, tf):
    # Calendar-month and week boundaries must not be approximated by fixed minutes.
    # Until a calendar adapter is supplied these remain explicitly unavailable.
    if tf in {"W1", "MN1"}:
        raise ValueError("CALENDAR_TIMEFRAME_NOT_AVAILABLE_IN_SYNTHETIC_LAB")
    step = TF_MINUTES[tf] * 60000
    groups = {}
    for row in m1:
        groups.setdefault(row[0] // step * step, []).append(row)
    out = []
    for t, rows in sorted(groups.items()):
        if len(rows) != step // 60000 or rows[0][0] != t or rows[-1][0] + 60000 != t + step:
            continue
        out.append({"time": t // 1000, "open": rows[0][1], "high": max(x[2] for x in rows),
                    "low": min(x[3] for x in rows), "close": rows[-1][4], "completeness": "COMPLETE",
                    "minutes_present": len(rows), "minutes_missing": 0})
    return out


def normalized_batches(result, version, tf, cutoff_ms, lifecycle_fixture=None):
    """Normalize native output, preserving source and definition uncertainty; never infer recognition."""
    docs = []
    for batch in result["batches"]:
        source, records = batch["source"], []
        visual = {s["id"]: s for s in batch.get("visual", {}).get("structures", [])}
        native = batch.get("raw", batch.get("records", []))
        for r in native:
            if source.startswith("MGCORE"):
                v = visual[r["structure_id"]]
                row = {"record_type": "STRUCTURE", "id": r["structure_id"], "type": r["structure_type"], "source": source,
                    "engine_version": r["engine_version"], "timeframe_ms": r["timeframe_ms"], "anchor_points": r["anchor_points"],
                    "geometry": r["geometry"], "available_at": r["available_at"], "valid_from": r["valid_from"],
                    "status": "CANDIDATE_UNVALIDATED", "validations": [], "invalidations": [],
                    "provenance": r["provenance"], "open_definitions": r["open_definitions"],
                    "why": v["why"], "definition_state": v["definition_state"], "experimental": v["experimental"],
                    "confirmation": v["confirmation"], "od_registry": batch["visual"]["od_registry"],
                    "params_hash": r["params_hash"], "overlay": v["overlay"], "label": v["label"], "color": v["color"]}
            else:
                row = {"record_type": "STRUCTURE", "id": r["id"], "type": r["type"], "source": source,
                    "engine_version": batch["provenance"]["engine_version"], "timeframe_ms": TF_MINUTES[tf] * 60000,
                    "anchor_points": r["anchors"], "geometry": r["geometry"], "available_at": r["available_at"], "valid_from": r["valid_from"],
                    "status": r["initial_status"], "status_history": r["status_history"], "validations": [], "invalidations": [],
                    "provenance": {"definition_basis": r["why"]}, "why": r["why"], "native_state": r["native_state"],
                    "open_definitions": ["TE03_SEMANTIC_UNVERIFIED"], "definition_state": "PARTIALLY_SOURCE_BACKED",
                    "confirmation": "NOT_VALIDATED", "experimental": True, "overlay": "D_WICK" if "DIAGONAL" in r["type"] else "H_BODY" if "BODY" in r["type"] else "H_WICK"}
            if row["available_at"] > cutoff_ms or any(a["t_available"] > cutoff_ms for a in row["anchor_points"]):
                raise ValueError("PRODUCER_CAUSAL_VIOLATION")
            # Controlled tests only: separate synthetic lifecycle evidence, never attributed to mgcore OD-08.
            if lifecycle_fixture and row["id"] == lifecycle_fixture["id"] and lifecycle_fixture["at"] <= cutoff_ms:
                row["status_history"] = [{"available_at": lifecycle_fixture["at"], "status": "INVALIDATED"}]
                row["lifecycle_origin"] = "SYNTHETIC_TEST_EVENT_NOT_RECOGNIZER"
            row["usable_at_cutoff"] = eligible(row, cutoff_ms)
            known = [h for h in row.get("status_history", []) if h["available_at"] <= cutoff_ms]
            terminal = next((h["status"] for h in known if h["status"] in {"INVALIDATED", "ARCHIVED", "SUPERSEDED"}), None)
            row["status_at_cutoff"] = terminal or (known[-1]["status"] if known else row["status"])
            records.append(row)
        if len({r["id"] for r in records}) != len(records):
            raise ValueError("DUPLICATE_PRODUCER_ID")
        docs.append({"schema": "nexus.chart.structures.v1-draft", "source": source, "time_unit": "ms",
            "dataset_id": DS, "dataset_version": version, "symbol": "GOLD", "clock_basis": "UTC",
            "epistemic_mode": "SYNTHETIC", "producer_artifact_sha256": result["provenance"]["lock_sha256"],
            "output_kind": "COMPUTED_PRODUCER", "producer_provenance": batch["provenance"], "records": records})
    return docs


def eligible(r, cutoff):
    # Terminal invalidations are cumulative; later ACTIVE cannot resurrect this immutable structure id.
    terminal = {"INVALIDATED", "ARCHIVED", "SUPERSEDED", "BROKEN"}
    if r["available_at"] > cutoff or r["valid_from"] > cutoff or r["status"] in {"INVALIDATED", "ARCHIVED", "SUPERSEDED"}:
        return False
    known = [h for h in r.get("status_history", []) if h["available_at"] <= cutoff]
    if any(h["status"] in {"INVALIDATED", "ARCHIVED", "SUPERSEDED"} for h in known):
        return False
    return (known[-1]["status"] if known else r["status"]) not in terminal

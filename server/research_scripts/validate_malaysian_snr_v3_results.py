#!/usr/bin/env python3
"""Independent QA for the Malaysian SNR V3 annual walk-forward artifact."""

from __future__ import annotations

import hashlib
import json
import math
import os


RESULT_PATH = "server/data_cache/malaysian_snr_v3_long_walkforward_v1.json"
OUT_PATH = "server/data_cache/malaysian_snr_v3_long_walkforward_v1_qa.json"


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _assert(condition, message, checks):
    if not condition:
        raise AssertionError(message)
    checks.append(message)


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def validate():
    with open(RESULT_PATH, encoding="utf-8") as handle:
        artifact = json.load(handle)
    checks = []
    warnings = []
    decompositions = []

    manifest = artifact["manifest"]
    _assert(manifest["source"] == "candles", "dataset source is candles", checks)
    for timeframe, minimum in (("1m", 300_000), ("5m", 60_000)):
        info = manifest["datasets"][timeframe]
        _assert(os.path.exists(info["path"]),
                f"{timeframe} dataset exists", checks)
        _assert(info["rows"] >= minimum,
                f"{timeframe} coverage threshold", checks)
        _assert(_sha256(info["path"]) == info["sha256"],
                f"{timeframe} checksum", checks)
        _assert(not any(info[key] for key in (
            "duplicate_timestamps", "invalid_or_unsorted_rows",
            "misaligned_timestamps")), f"{timeframe} quality counters", checks)

    for scope_name, scope in artifact["scopes"].items():
        eligible = []
        for candidate in scope["development_ranking"]:
            metrics = [fold["metrics"] for fold in candidate["development"]]
            assessment = candidate["assessment"]
            total = sum(int(row["trades"]) for row in metrics)
            weighted = (sum(float(row["expectancy_r"]) * int(row["trades"])
                            for row in metrics) / total if total else 0.0)
            _assert(total == assessment["total_trades"],
                    f"{scope_name}/{candidate['variant']} trade total", checks)
            _assert(math.isclose(
                weighted, float(assessment["weighted_expectancy_r"]),
                abs_tol=1e-6),
                f"{scope_name}/{candidate['variant']} weighted expectancy",
                checks)
            if assessment["eligible"]:
                eligible.append(candidate)

            complete = True
            trades = []
            for fold in candidate["development"]:
                listed = fold["trades"]
                if len(listed) != int(fold["metrics"]["trades"]):
                    complete = False
                trades.extend(listed)
            if complete and trades:
                net = _mean([float(trade["r"]) for trade in trades])
                gross = _mean([float(trade["r_gross"]) for trade in trades])
                _assert(math.isclose(
                    net, float(assessment["weighted_expectancy_r"]),
                    abs_tol=0.006),
                    f"{scope_name}/{candidate['variant']} trade-level net R",
                    checks)
                decompositions.append({
                    "scope": scope_name,
                    "variant": candidate["variant"],
                    "trades": len(trades),
                    "gross_expectancy_r": round(gross, 6),
                    "net_expectancy_r": round(net, 6),
                    "cost_drag_r": round(gross - net, 6),
                })
            elif trades:
                warnings.append(
                    f"{scope_name}/{candidate['variant']}: trade list capped; "
                    "trade-level cost decomposition not certified")

        verdict = scope["verdict"]
        if not eligible:
            _assert(verdict == "FAIL_DEVELOPMENT",
                    f"{scope_name} development gate verdict", checks)
            continue
        _assert(scope["selected_development"]["variant"] ==
                eligible[0]["variant"],
                f"{scope_name} selected eligible candidate", checks)
        validation_failed = any(scope["validation_failures"].values())
        if validation_failed:
            _assert(verdict == "FAIL_VALIDATION_FINAL_REMAINS_SEALED",
                    f"{scope_name} validation gate verdict", checks)
            _assert("final" not in scope,
                    f"{scope_name} final remains sealed", checks)
        else:
            _assert("final" in scope, f"{scope_name} final opened", checks)

    qa = {
        "schema_version": 1,
        "status": "PASS",
        "result_path": RESULT_PATH,
        "checks_passed": len(checks),
        "checks": checks,
        "warnings": sorted(set(warnings)),
        "certified_cost_decompositions": decompositions,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(qa, handle, indent=2, ensure_ascii=False)
    return qa


if __name__ == "__main__":
    print(json.dumps(validate(), indent=2, ensure_ascii=False))

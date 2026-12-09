#!/usr/bin/env python3
"""Matrice completa su export CSV pluriennale congelato, con checkpoint."""
import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, "server/research_scripts")
import execution_matrix_200 as matrix

SCHEMA_VERSION = 1


def _fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write(path, fingerprint, base_timeframe, results):
    artifact = {
        "schema_version": SCHEMA_VERSION,
        "dataset": {
            "path": os.path.abspath(path), "sha256": fingerprint,
            "base_timeframe": base_timeframe,
        },
        "protocol": {
            "train": matrix.TRAIN_RANGE, "validation": matrix.VALIDATION_RANGE,
            "test": matrix.TEST_RANGE, "start_equity": matrix.START_EQUITY,
            "risk_pct": matrix.RISK_PCT, "variants": matrix.VARIANTS,
        },
        "results": results,
    }
    out_path = "server/data_cache/long_horizon_csv_matrix_v1.json"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2, sort_keys=True)
    os.replace(tmp, out_path)
    return out_path


def _checkpoint(fingerprint, base_timeframe):
    path = "server/data_cache/long_horizon_csv_matrix_v1.json"
    if not os.path.exists(path):
        return {}
    try:
        artifact = json.load(open(path, encoding="utf-8"))
        dataset = artifact.get("dataset", {})
        if (artifact.get("schema_version") != SCHEMA_VERSION or
                dataset.get("sha256") != fingerprint or
                dataset.get("base_timeframe") != base_timeframe):
            return {}
        return {f"{r['strategy']}|{r['timeframe']}": r
                for r in artifact.get("results", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--base-timeframe", default="15m",
                        choices=("15m", "30m", "1h", "4h", "1d"))
    args = parser.parse_args()
    fingerprint = _fingerprint(args.csv)
    targets = matrix._load_targets(limit=None)
    checkpoint = _checkpoint(fingerprint, args.base_timeframe)
    results = []
    t0 = time.time()
    for index, (strategy, timeframe) in enumerate(targets, 1):
        key = f"{strategy}|{timeframe}"
        result = checkpoint.get(key)
        if result is None:
            try:
                result = matrix.evaluate(
                    strategy, timeframe, data_provider="csv",
                    data_path=args.csv, data_timeframe=args.base_timeframe)
            except Exception as exc:
                result = {"strategy": strategy, "timeframe": timeframe,
                          "verdict": "ERROR", "reason": str(exc)}
            if result["verdict"] != "ERROR":
                checkpoint[key] = result
        results.append(result)
        out = _write(args.csv, fingerprint, args.base_timeframe, results)
        print(f"[{index}/{len(targets)}] {strategy} {timeframe}: "
              f"{result['verdict']} ({time.time()-t0:.1f}s)", flush=True)
    print(f"Artefatto: {out}")


if __name__ == "__main__":
    main()

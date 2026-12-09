#!/usr/bin/env python3
"""Resumable 12-month XAUUSD M1/M5 bid/ask history acquisition."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, "server")

from dukascopy_quote_bars import fetch_day_candle_bars, fetch_day_quote_bars


SYMBOL = "XAUUSD"
FIELDS = (
    "time", "open", "high", "low", "close",
    "bid_open", "ask_open", "spread_open", "spread_mean",
    "spread_median", "spread_p95", "spread_max", "tick_count",
)


def _paths(output_dir):
    return {
        "1m": os.path.join(output_dir, "dukascopy_xauusd_m1_12m.csv"),
        "5m": os.path.join(output_dir, "dukascopy_xauusd_m5_12m.csv"),
        "progress": os.path.join(
            output_dir, "dukascopy_low_tf_12m_progress.json"),
        "manifest": os.path.join(
            output_dir, "dukascopy_low_tf_12m_manifest.json"),
    }


def _atomic_json(path, payload):
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    os.replace(temporary, path)


def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _scan_csv(path, timeframe_minutes):
    rows = duplicates = invalid = misaligned = 0
    first = last = previous = None
    spread_open = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows += 1
            timestamp = row["time"]
            dt = datetime.fromisoformat(timestamp)
            if previous is not None and timestamp <= previous:
                duplicates += int(timestamp == previous)
                invalid += int(timestamp < previous)
            previous = timestamp
            first = first or timestamp
            last = timestamp
            if dt.minute % timeframe_minutes or dt.second:
                misaligned += 1
            o, h, low, close = (
                float(row[key]) for key in ("open", "high", "low", "close"))
            if h < max(o, low, close) or low > min(o, h, close):
                invalid += 1
            spread_open.append(float(row["spread_open"]))
    spread_open.sort()
    percentile = lambda q: (
        spread_open[int(round((len(spread_open) - 1) * q))]
        if spread_open else None)
    return {
        "rows": rows,
        "first_bar": first,
        "last_bar": last,
        "duplicate_timestamps": duplicates,
        "invalid_or_unsorted_rows": invalid,
        "misaligned_timestamps": misaligned,
        "spread_open_median": round(percentile(0.5), 5)
        if spread_open else None,
        "spread_open_p95": round(percentile(0.95), 5)
        if spread_open else None,
        "spread_open_max": round(spread_open[-1], 5)
        if spread_open else None,
        "sha256": _hash_file(path),
    }


def fetch_history(start, end, workers, output_dir, day_retries=3,
                  source="candles"):
    os.makedirs(output_dir, exist_ok=True)
    paths = _paths(output_dir)
    contract = {
        "symbol": SYMBOL,
        "start_date": str(start.date()),
        "end_date": str(end.date()),
        "source": source,
    }
    progress = None
    if os.path.exists(paths["progress"]):
        with open(paths["progress"], encoding="utf-8") as handle:
            candidate = json.load(handle)
        if all(candidate.get(key) == value for key, value in contract.items()):
            progress = candidate
    if progress and all(os.path.exists(paths[tf]) for tf in ("1m", "5m")):
        day = datetime.strptime(
            progress["last_day_done"], "%Y-%m-%d").replace(
                tzinfo=timezone.utc) + timedelta(days=1)
        days_done = int(progress["days_done"])
        rows = {tf: int(progress["rows"][tf]) for tf in ("1m", "5m")}
        file_mode = "a"
        print(
            f"[low-tf] resume at {day.date()} with "
            f"{rows['1m']} M1 and {rows['5m']} M5 bars", flush=True)
    else:
        day = start
        days_done = 0
        rows = {"1m": 0, "5m": 0}
        file_mode = "w"

    handles = {}
    writers = {}
    started = time.time()
    try:
        for timeframe in ("1m", "5m"):
            handles[timeframe] = open(
                paths[timeframe], file_mode, newline="", encoding="utf-8")
            writers[timeframe] = csv.DictWriter(
                handles[timeframe], fieldnames=FIELDS, extrasaction="ignore")
            if file_mode == "w":
                writers[timeframe].writeheader()

        total_days = (end - start).days + 1
        while day <= end:
            if day.weekday() < 5:
                daily = None
                last_error = None
                for attempt in range(int(day_retries)):
                    try:
                        fetcher = (fetch_day_candle_bars
                                   if source == "candles"
                                   else fetch_day_quote_bars)
                        daily = fetcher(SYMBOL, day, max_workers=workers)
                        break
                    except Exception as exc:
                        last_error = exc
                        print(
                            f"[low-tf] retry day {day.date()} "
                            f"{attempt + 1}/{day_retries}: {str(exc)[:180]}",
                            flush=True,
                        )
                        if attempt + 1 < int(day_retries):
                            time.sleep(2.0 * (attempt + 1))
                if daily is None:
                    raise RuntimeError(
                        f"failed complete day {day.date()} after "
                        f"{day_retries} attempts") from last_error
                for timeframe in ("1m", "5m"):
                    writers[timeframe].writerows(daily[timeframe])
                    handles[timeframe].flush()
                    rows[timeframe] += len(daily[timeframe])
            days_done += 1
            _atomic_json(paths["progress"], {
                **contract,
                "last_day_done": str(day.date()),
                "days_done": days_done,
                "days_total": total_days,
                "rows": rows,
                "elapsed_seconds_this_run": round(time.time() - started, 1),
            })
            if days_done % 5 == 0 or day == end:
                print(
                    f"[low-tf] {days_done}/{total_days} {day.date()} - "
                    f"M1={rows['1m']} M5={rows['5m']} - "
                    f"{time.time() - started:.0f}s", flush=True)
            day += timedelta(days=1)
    finally:
        for handle in handles.values():
            handle.close()

    manifest = {
        "schema_version": 1,
        **contract,
        "provider": (
            "Dukascopy Jetta historical M1 BID/ASK candles"
            if source == "candles"
            else "Dukascopy historical BID/ASK ticks"),
        "price_basis": (
            "midpoint OHLC from BID/ASK candles; executable BID/ASK opening "
            "quote and opening spread retained"
            if source == "candles"
            else "midpoint OHLC; BID/ASK and spread distribution retained"),
        "spread_statistics": (
            "spread_open is historical; distribution columns are blank"
            if source == "candles"
            else "historical open/mean/median/p95/max from ticks"),
        "broker_warning": (
            "Dukascopy spread is not the user's broker spread; use it as a "
            "historical execution reference and replay the chosen broker spec"
        ),
        "datasets": {
            "1m": {"path": paths["1m"], **_scan_csv(paths["1m"], 1)},
            "5m": {"path": paths["5m"], **_scan_csv(paths["5m"], 5)},
        },
    }
    if any(
            info["duplicate_timestamps"] or
            info["invalid_or_unsorted_rows"] or
            info["misaligned_timestamps"]
            for info in manifest["datasets"].values()):
        raise RuntimeError("low-timeframe dataset failed quality validation")
    _atomic_json(paths["manifest"], manifest)
    print(json.dumps(manifest, indent=2), flush=True)
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True, help="UTC date YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="UTC date YYYY-MM-DD")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--day-retries", type=int, default=3)
    parser.add_argument(
        "--source", choices=("candles", "ticks"), default="candles",
        help="fast official M1 BID/ASK candles or raw tick aggregation")
    parser.add_argument(
        "--output-dir", default="server/data_cache",
        help="directory for CSV, progress and manifest")
    args = parser.parse_args()
    start = datetime.strptime(args.start, "%Y-%m-%d").replace(
        tzinfo=timezone.utc)
    end = datetime.strptime(args.end, "%Y-%m-%d").replace(
        tzinfo=timezone.utc)
    if end < start:
        parser.error("--end must not be before --start")
    fetch_history(
        start, end, args.workers, args.output_dir,
        day_retries=args.day_retries, source=args.source)


if __name__ == "__main__":
    main()

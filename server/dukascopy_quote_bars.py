"""Compact Dukascopy bid/ask bars for long low-timeframe research.

Unlike :mod:`dukascopy_fetch`, this module does not persist every tick as JSON.
It aggregates the hourly bid/ask stream directly into M1 and M5 bars and
stores one compact, atomic daily cache.  OHLC values use the quote midpoint;
the original bid/ask opening quote and spread distribution remain available
for execution-cost replay.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import lzma
import math
import os
import struct
import time
import urllib.error
import urllib.request


POINT_DIVISOR = {"XAUUSD": 1000.0}
CACHE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "data_cache", "dukascopy_quote_bars")
JETTA_CACHE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "data_cache", "dukascopy_candle_bars")
JETTA_SYMBOLS = {"XAUUSD": "XAU-USD"}


def _hour_url(symbol: str, hour: datetime) -> str:
    return (f"https://datafeed.dukascopy.com/datafeed/{symbol}/"
            f"{hour.year}/{hour.month - 1:02d}/{hour.day:02d}/"
            f"{hour.hour:02d}h_ticks.bi5")


def _candle_url(symbol: str, side: str, day: datetime) -> str:
    instrument = JETTA_SYMBOLS.get(symbol.upper())
    if instrument is None:
        raise ValueError(f"Jetta candle symbol not configured: {symbol}")
    side = side.upper()
    if side not in {"BID", "ASK"}:
        raise ValueError(f"invalid offer side: {side}")
    return (
        "https://jetta.dukascopy.com/v1/candles/minute/"
        f"{instrument}/{side}/{day.year}/{day.month}/{day.day}")


def _fetch_json(url: str, timeout: int = 30, retries: int = 5):
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 NEXUS-low-tf-research"})
    last_error = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"times": []}
            last_error = exc
        except Exception as exc:  # pragma: no cover - network-specific classes
            last_error = exc
        time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(
        f"Dukascopy JSON fetch failed after {retries} attempts: "
        f"{url} ({last_error})")


def decode_candle_payload(payload: dict) -> list[dict]:
    """Decode the delta-compressed M1 JSON used by Dukascopy's widget."""
    times = payload.get("times") or []
    opens = payload.get("opens") or []
    highs = payload.get("highs") or []
    lows = payload.get("lows") or []
    closes = payload.get("closes") or []
    lengths = {len(values) for values in (times, opens, highs, lows, closes)}
    if not times:
        return []
    if lengths != {len(times)}:
        raise RuntimeError("inconsistent Dukascopy candle payload")
    shift = int(payload.get("shift") or 1)
    multiplier = float(payload.get("multiplier") or 1.0)
    if shift <= 0 or multiplier <= 0:
        raise RuntimeError("invalid Dukascopy candle scale")
    precision = 1 if multiplier >= 1 else 10 ** abs(
        math.floor(math.log10(multiplier)))

    timestamp = int(payload.get("timestamp") or 0)
    values = {
        "open": float(payload.get("open") or 0.0),
        "high": float(payload.get("high") or 0.0),
        "low": float(payload.get("low") or 0.0),
        "close": float(payload.get("close") or 0.0),
    }
    deltas = {
        "open": opens, "high": highs, "low": lows, "close": closes,
    }
    bars = []
    for index, time_delta in enumerate(times):
        timestamp += shift * int(time_delta)
        for field in values:
            scaled = (values[field]
                      + float(deltas[field][index]) * multiplier) * precision
            values[field] = math.floor(scaled + 0.5) / precision
        bars.append({"timestamp_ms": timestamp, **values})
    return bars


def combine_bid_ask_candles(bid_bars, ask_bars) -> list[dict]:
    """Create executable-quote-aware midpoint M1 bars."""
    bid_by_time = {int(row["timestamp_ms"]): row for row in bid_bars}
    ask_by_time = {int(row["timestamp_ms"]): row for row in ask_bars}
    if bid_by_time.keys() != ask_by_time.keys():
        missing_bid = len(ask_by_time.keys() - bid_by_time.keys())
        missing_ask = len(bid_by_time.keys() - ask_by_time.keys())
        raise RuntimeError(
            "Dukascopy BID/ASK candle timestamps differ: "
            f"missing_bid={missing_bid}, missing_ask={missing_ask}")
    rows = []
    for timestamp_ms in sorted(bid_by_time):
        bid = bid_by_time[timestamp_ms]
        ask = ask_by_time[timestamp_ms]
        spread_open = float(ask["open"]) - float(bid["open"])
        if spread_open < 0:
            raise RuntimeError("Dukascopy ASK open below BID open")
        row = {
            "time": datetime.fromtimestamp(
                timestamp_ms / 1000, tz=timezone.utc).strftime(
                    "%Y-%m-%d %H:%M"),
            "bid_open": round(float(bid["open"]), 5),
            "ask_open": round(float(ask["open"]), 5),
            "spread_open": round(spread_open, 5),
        }
        for field in ("open", "high", "low", "close"):
            row[field] = round(
                (float(bid[field]) + float(ask[field])) / 2.0, 5)
        rows.append(row)
    return rows


def resample_quote_bars(bars, timeframe_minutes: int) -> list[dict]:
    """Resample quote-aware midpoint M1 bars without inventing spread stats."""
    timeframe_minutes = int(timeframe_minutes)
    if timeframe_minutes <= 0:
        raise ValueError("timeframe_minutes must be positive")
    buckets = {}
    for bar in bars:
        timestamp = datetime.strptime(
            bar["time"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        key = int(timestamp.timestamp()) // (timeframe_minutes * 60)
        buckets.setdefault(key, []).append(bar)
    output = []
    for key in sorted(buckets):
        group = buckets[key]
        output.append({
            "time": datetime.fromtimestamp(
                key * timeframe_minutes * 60, tz=timezone.utc).strftime(
                    "%Y-%m-%d %H:%M"),
            "open": group[0]["open"],
            "high": max(item["high"] for item in group),
            "low": min(item["low"] for item in group),
            "close": group[-1]["close"],
            "bid_open": group[0]["bid_open"],
            "ask_open": group[0]["ask_open"],
            "spread_open": group[0]["spread_open"],
        })
    return output


def _fetch_hour_quotes(symbol: str, hour: datetime, timeout: int = 30,
                       retries: int = 5) -> list[tuple[int, float, float]]:
    """Return ``(epoch_ms, bid, ask)`` records for a UTC hour."""
    request = urllib.request.Request(
        _hour_url(symbol, hour),
        headers={"User-Agent": "Mozilla/5.0 NEXUS-low-tf-research"},
    )
    compressed = None
    last_error = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                compressed = response.read()
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []
            last_error = exc
        except Exception as exc:  # pragma: no cover - network-specific classes
            last_error = exc
        time.sleep(0.5 * (attempt + 1))
    if compressed is None:
        raise RuntimeError(
            f"Dukascopy fetch failed after {retries} attempts: "
            f"{_hour_url(symbol, hour)} ({last_error})")
    if not compressed:
        return []
    try:
        raw = lzma.decompress(compressed, format=lzma.FORMAT_ALONE)
    except lzma.LZMAError:
        return []
    divisor = POINT_DIVISOR.get(symbol.upper(), 100000.0)
    hour_epoch_ms = int(
        hour.replace(minute=0, second=0, microsecond=0).timestamp() * 1000)
    records = []
    for offset in range(0, len(raw) - len(raw) % 20, 20):
        millis, ask_raw, bid_raw, _ask_volume, _bid_volume = struct.unpack(
            ">IIIff", raw[offset:offset + 20])
        ask = ask_raw / divisor
        bid = bid_raw / divisor
        if ask <= 0 or bid <= 0 or ask < bid:
            continue
        records.append((hour_epoch_ms + millis, bid, ask))
    return records


def _percentile(sorted_values, quantile):
    if not sorted_values:
        return None
    index = int(round((len(sorted_values) - 1) * float(quantile)))
    return sorted_values[max(0, min(index, len(sorted_values) - 1))]


def aggregate_quotes(quotes, timeframe_minutes: int) -> list[dict]:
    """Aggregate bid/ask ticks into midpoint OHLC plus spread statistics."""
    timeframe_minutes = int(timeframe_minutes)
    if timeframe_minutes <= 0:
        raise ValueError("timeframe_minutes must be positive")
    bucket_ms = timeframe_minutes * 60 * 1000
    buckets = {}
    for timestamp_ms, bid, ask in quotes:
        bucket = int(timestamp_ms) // bucket_ms * bucket_ms
        midpoint = (float(bid) + float(ask)) / 2.0
        spread = float(ask) - float(bid)
        row = buckets.get(bucket)
        if row is None:
            buckets[bucket] = {
                "open": midpoint, "high": midpoint,
                "low": midpoint, "close": midpoint,
                "bid_open": float(bid), "ask_open": float(ask),
                "spread_open": spread, "spread_sum": spread,
                "spreads": [spread], "tick_count": 1,
            }
            continue
        row["high"] = max(row["high"], midpoint)
        row["low"] = min(row["low"], midpoint)
        row["close"] = midpoint
        row["spread_sum"] += spread
        row["spreads"].append(spread)
        row["tick_count"] += 1

    bars = []
    for bucket in sorted(buckets):
        row = buckets[bucket]
        spreads = sorted(row.pop("spreads"))
        count = row["tick_count"]
        bars.append({
            "time": datetime.fromtimestamp(
                bucket / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": round(row["open"], 5),
            "high": round(row["high"], 5),
            "low": round(row["low"], 5),
            "close": round(row["close"], 5),
            "bid_open": round(row["bid_open"], 5),
            "ask_open": round(row["ask_open"], 5),
            "spread_open": round(row["spread_open"], 5),
            "spread_mean": round(row["spread_sum"] / count, 5),
            "spread_median": round(_percentile(spreads, 0.5), 5),
            "spread_p95": round(_percentile(spreads, 0.95), 5),
            "spread_max": round(spreads[-1], 5),
            "tick_count": count,
        })
    return bars


def _cache_path(symbol: str, day: datetime) -> str:
    directory = os.path.join(CACHE_DIR, symbol.upper())
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, day.strftime("%Y-%m-%d") + ".json")


def _atomic_json(path, payload):
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, separators=(",", ":"))
    os.replace(temporary, path)


def fetch_day_quote_bars(symbol: str, day: datetime, max_workers: int = 8):
    """Fetch a complete UTC day and atomically cache M1 and M5 quote bars."""
    symbol = symbol.upper()
    path = _cache_path(symbol, day)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        return payload["bars"]

    hours = [day.replace(
        hour=hour, minute=0, second=0, microsecond=0,
        tzinfo=day.tzinfo or timezone.utc) for hour in range(24)]
    quotes = []
    failures = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_fetch_hour_quotes, symbol, hour): hour
            for hour in hours
        }
        for future in as_completed(futures):
            hour = futures[future]
            try:
                quotes.extend(future.result())
            except Exception as exc:
                failures.append((hour.isoformat(), str(exc)))
    # The workspace proxy can drop concurrent connections even when the same
    # URL succeeds immediately afterwards.  Retry only the failed hours in a
    # serial pass; never turn a transport failure into an empty market hour.
    if failures:
        retry_hours = [datetime.fromisoformat(hour) for hour, _ in failures]
        failures = []
        for hour in retry_hours:
            try:
                quotes.extend(_fetch_hour_quotes(symbol, hour))
            except Exception as exc:
                failures.append((hour.isoformat(), str(exc)))
    if failures:
        examples = "; ".join(
            f"{hour}: {message[:100]}" for hour, message in failures[:3])
        raise RuntimeError(
            f"incomplete Dukascopy day {symbol} {day.date()}: "
            f"{len(failures)} failed hours; cache not written; {examples}")
    quotes.sort(key=lambda item: item[0])
    bars = {
        "1m": aggregate_quotes(quotes, 1),
        "5m": aggregate_quotes(quotes, 5),
    }
    encoded = json.dumps(
        bars, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = {
        "schema_version": 1,
        "symbol": symbol,
        "date": day.strftime("%Y-%m-%d"),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "bars": bars,
    }
    _atomic_json(path, payload)
    return bars


def _jetta_cache_path(symbol: str, day: datetime) -> str:
    directory = os.path.join(JETTA_CACHE_DIR, symbol.upper())
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, day.strftime("%Y-%m-%d") + ".json")


def fetch_day_candle_bars(symbol: str, day: datetime, max_workers: int = 2):
    """Fetch compact official M1 BID/ASK candles and derive M1/M5 bars."""
    symbol = symbol.upper()
    path = _jetta_cache_path(symbol, day)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        return payload["bars"]

    payloads = {}
    failures = []
    with ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 2))) as executor:
        futures = {
            executor.submit(_fetch_json, _candle_url(symbol, side, day)): side
            for side in ("BID", "ASK")
        }
        for future in as_completed(futures):
            side = futures[future]
            try:
                payloads[side] = future.result()
            except Exception as exc:
                failures.append((side, str(exc)))
    if failures:
        details = "; ".join(f"{side}: {message[:160]}"
                            for side, message in failures)
        raise RuntimeError(
            f"incomplete Dukascopy candle day {symbol} {day.date()}: "
            f"{details}")

    m1 = combine_bid_ask_candles(
        decode_candle_payload(payloads["BID"]),
        decode_candle_payload(payloads["ASK"]),
    )
    bars = {"1m": m1, "5m": resample_quote_bars(m1, 5)}
    encoded = json.dumps(
        bars, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = {
        "schema_version": 1,
        "source": "Dukascopy Jetta M1 BID/ASK candles",
        "symbol": symbol,
        "date": day.strftime("%Y-%m-%d"),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "bars": bars,
    }
    _atomic_json(path, payload)
    return bars

from datetime import datetime, timezone

import dukascopy_quote_bars as dqb
import pytest


def test_aggregate_quotes_retains_bid_ask_and_spread_distribution():
    start = int(datetime(
        2026, 1, 5, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
    quotes = [
        (start, 100.0, 100.4),
        (start + 20_000, 101.0, 101.6),
        (start + 60_000, 99.5, 100.5),
    ]
    bars = dqb.aggregate_quotes(quotes, 1)

    assert len(bars) == 2
    assert bars[0]["open"] == 100.2
    assert bars[0]["high"] == 101.3
    assert bars[0]["low"] == 100.2
    assert bars[0]["close"] == 101.3
    assert bars[0]["bid_open"] == 100.0
    assert bars[0]["ask_open"] == 100.4
    assert bars[0]["spread_mean"] == 0.5
    assert bars[0]["spread_p95"] == 0.6
    assert bars[0]["tick_count"] == 2


def test_failed_hour_never_writes_partial_quote_bar_day(
        monkeypatch, tmp_path):
    monkeypatch.setattr(dqb, "CACHE_DIR", str(tmp_path))

    def fake_hour(symbol, hour):
        calls[hour.hour] = calls.get(hour.hour, 0) + 1
        if hour.hour == 3:
            raise RuntimeError("network down")
        return []

    calls = {}
    monkeypatch.setattr(dqb, "_fetch_hour_quotes", fake_hour)
    day = datetime(2026, 1, 5, tzinfo=timezone.utc)
    try:
        dqb.fetch_day_quote_bars("XAUUSD", day, max_workers=2)
        assert False, "a partial day must fail closed"
    except RuntimeError as exc:
        assert "cache not written" in str(exc)
    assert calls[3] == 2
    assert not list(tmp_path.rglob("*.json"))


def test_complete_day_is_cached_and_reused(monkeypatch, tmp_path):
    monkeypatch.setattr(dqb, "CACHE_DIR", str(tmp_path))
    start = int(datetime(
        2026, 1, 5, tzinfo=timezone.utc).timestamp() * 1000)
    calls = []

    def fake_hour(symbol, hour):
        calls.append(hour.hour)
        return [(start + hour.hour * 3_600_000, 100.0, 100.2)]

    monkeypatch.setattr(dqb, "_fetch_hour_quotes", fake_hour)
    day = datetime(2026, 1, 5, tzinfo=timezone.utc)
    first = dqb.fetch_day_quote_bars("XAUUSD", day, max_workers=2)
    second = dqb.fetch_day_quote_bars("XAUUSD", day, max_workers=2)

    assert first == second
    assert len(calls) == 24
    assert len(first["1m"]) == 24
    assert len(first["5m"]) == 24


def test_decode_delta_compressed_candle_payload():
    payload = {
        "timestamp": 1_704_240_000_000,
        "shift": 60_000,
        "multiplier": 0.001,
        "open": 2059.475,
        "high": 2059.545,
        "low": 2059.155,
        "close": 2059.155,
        "times": [0, 1],
        "opens": [0, -300],
        "highs": [0, -140],
        "lows": [0, 20],
        "closes": [0, 230],
    }
    bars = dqb.decode_candle_payload(payload)
    assert bars[0] == {
        "timestamp_ms": 1_704_240_000_000,
        "open": 2059.475,
        "high": 2059.545,
        "low": 2059.155,
        "close": 2059.155,
    }
    assert bars[1]["timestamp_ms"] == 1_704_240_060_000
    assert bars[1]["open"] == 2059.175
    assert bars[1]["close"] == 2059.385


def test_combine_bid_ask_and_resample_without_inventing_distribution():
    bid = [
        {"timestamp_ms": 0, "open": 100, "high": 102,
         "low": 99, "close": 101},
        {"timestamp_ms": 60_000, "open": 101, "high": 103,
         "low": 100, "close": 102},
    ]
    ask = [
        {"timestamp_ms": 0, "open": 100.4, "high": 102.4,
         "low": 99.4, "close": 101.4},
        {"timestamp_ms": 60_000, "open": 101.6, "high": 103.6,
         "low": 100.6, "close": 102.6},
    ]
    m1 = dqb.combine_bid_ask_candles(bid, ask)
    assert m1[0]["open"] == 100.2
    assert m1[0]["spread_open"] == 0.4
    assert "spread_p95" not in m1[0]
    m5 = dqb.resample_quote_bars(m1, 5)
    assert len(m5) == 1
    assert m5[0]["open"] == 100.2
    assert m5[0]["high"] == 103.3
    assert m5[0]["close"] == 102.3
    assert m5[0]["spread_open"] == 0.4


def test_combine_bid_ask_fails_closed_on_timestamp_mismatch():
    bid = [{"timestamp_ms": 0, "open": 1, "high": 1,
            "low": 1, "close": 1}]
    ask = [{"timestamp_ms": 60_000, "open": 2, "high": 2,
            "low": 2, "close": 2}]
    with pytest.raises(RuntimeError, match="timestamps differ"):
        dqb.combine_bid_ask_candles(bid, ask)

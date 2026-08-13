import json
import backtest as bt
import dukascopy_fetch as dk
from datetime import datetime, timezone


def candle(ts, price):
    return {"time": ts, "open": price, "high": price + 1,
            "low": price - 1, "close": price + 0.5}


def test_resample_uses_time_buckets_and_never_bridges_market_gap():
    rows = [
        candle("2026-01-02 23:45", 100),
        candle("2026-01-05 00:00", 110),
    ]
    out = bt._resample_minutes(rows, 60)
    assert len(out) == 2
    assert out[0]["time"] == "2026-01-02 23:00"
    assert out[1]["time"] == "2026-01-05 00:00"


def test_dukascopy_provider_requires_complete_local_snapshot(monkeypatch, tmp_path):
    path = tmp_path / "m15.json"
    monkeypatch.setattr(bt, "_DUKASCOPY_M15_PATH", str(path))
    bt._DUKASCOPY_CACHE.clear()
    try:
        bt._fetch_dukascopy_snapshot("XAUUSD", "1h")
        assert False, "snapshot mancante doveva fallire"
    except RuntimeError as exc:
        assert "non ancora scaricato" in str(exc)


def test_dukascopy_provider_returns_stable_fingerprint(monkeypatch, tmp_path):
    path = tmp_path / "m15.json"
    rows = [candle(f"2026-01-{1 + i // 96:02d} {(i % 96) // 4:02d}:{(i % 4) * 15:02d}", 100 + i)
            for i in range(192)]
    path.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(bt, "_DUKASCOPY_M15_PATH", str(path))
    bt._DUKASCOPY_CACHE.clear()
    candles, source = bt._fetch_dukascopy_snapshot("XAUUSD", "1h")
    assert len(candles) == 48
    assert source.startswith("dukascopy:")


def test_failed_hour_never_creates_partial_day_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(dk, "CACHE_DIR", str(tmp_path))
    def fake_hour(symbol, hour):
        if hour.hour == 3:
            raise RuntimeError("network down")
        return []
    monkeypatch.setattr(dk, "_fetch_hour_ticks", fake_hour)
    day = datetime(2026, 1, 5, tzinfo=timezone.utc)
    try:
        dk.fetch_day_ticks("XAUUSD", day, max_workers=2)
        assert False, "una giornata parziale doveva fallire"
    except RuntimeError as exc:
        assert "cache non scritta" in str(exc)
    assert not list(tmp_path.rglob("*.json"))

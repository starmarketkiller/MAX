import csv
import backtest as bt
from datetime import datetime, timedelta


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["time", "open", "high", "low", "close"])
        writer.writeheader()
        writer.writerows(rows)


def rows(n=100):
    return [{"time": f"2026-01-{1 + i // 24:02d} {i % 24:02d}:00",
             "open": 100 + i, "high": 102 + i, "low": 99 + i, "close": 101 + i}
            for i in range(n)]


def test_csv_provider_is_frozen_by_content_hash(tmp_path):
    path = tmp_path / "xau.csv"
    write_csv(path, rows())
    first, source_a = bt._fetch_csv_snapshot(str(path))
    second, source_b = bt._fetch_csv_snapshot(str(path))
    assert first == second
    assert source_a == source_b
    assert source_a.startswith("csv:")


def test_csv_provider_rejects_duplicate_timestamps(tmp_path):
    path = tmp_path / "xau.csv"
    data = rows()
    data[-1]["time"] = data[0]["time"]
    write_csv(path, data)
    try:
        bt._fetch_csv_snapshot(str(path))
        assert False, "timestamp duplicato doveva fallire"
    except RuntimeError as exc:
        assert "duplicato" in str(exc)


def test_csv_provider_rejects_impossible_ohlc(tmp_path):
    path = tmp_path / "xau.csv"
    data = rows()
    data[20]["high"] = 1
    write_csv(path, data)
    try:
        bt._fetch_csv_snapshot(str(path))
        assert False, "OHLC impossibile doveva fallire"
    except RuntimeError as exc:
        assert "OHLC invalido" in str(exc)


def test_m15_resamples_to_all_research_timeframes_without_crossing_weeks():
    start = datetime(2026, 1, 1)
    data = []
    for i in range(96 * 8):
        ts = start + timedelta(minutes=15 * i)
        data.append({"time": ts.strftime("%Y-%m-%d %H:%M"),
                     "open": 100 + i, "high": 102 + i,
                     "low": 99 + i, "close": 101 + i})
    hourly = bt._resample_timeframe(data, "15m", "1h", source_id="fixture-h1")
    four_hour = bt._resample_timeframe(data, "15m", "4h", source_id="fixture-h4")
    daily = bt._resample_timeframe(data, "15m", "1d", source_id="fixture-d1")
    weekly = bt._resample_timeframe(data, "15m", "1wk", source_id="fixture-w1")
    assert len(hourly) == 24 * 8
    assert len(four_hour) == 6 * 8
    assert len(daily) == 8
    assert weekly[0]["time"].endswith("00:00")


def test_quote_aware_resample_keeps_opening_spread():
    data = []
    start = datetime(2026, 1, 5, 10, 0)
    for index in range(3):
        data.append({
            "time": (start + timedelta(minutes=5 * index)).strftime(
                "%Y-%m-%d %H:%M"),
            "open": 100 + index, "high": 101 + index,
            "low": 99 + index, "close": 100.5 + index,
            "bid_open": 99.8 + index, "ask_open": 100.2 + index,
            "spread_open": 0.4 + index * 0.1,
            "spread_mean": 0.4 + index * 0.1,
            "spread_p95": 0.5 + index * 0.1,
            "spread_max": 0.6 + index * 0.1,
            "tick_count": 10 + index,
        })
    result = bt._resample_timeframe(
        data, "5m", "15m", source_id="quote-aware-fixture")

    assert len(result) == 1
    assert result[0]["spread_open"] == 0.4
    assert result[0]["bid_open"] == 99.8
    assert result[0]["ask_open"] == 100.2
    assert result[0]["spread_max"] == 0.8
    assert result[0]["tick_count"] == 33


def test_csv_provider_forbids_upsampling():
    try:
        bt._resample_timeframe(rows(), "1h", "15m", source_id="fixture-up")
        assert False, "upsampling doveva essere vietato"
    except ValueError as exc:
        assert "upsampling vietato" in str(exc)


def test_csv_provider_retains_historical_spread_for_dynamic_costs(tmp_path):
    path = tmp_path / "xau_quotes.csv"
    data = rows(120)
    for row in data:
        row["bid_open"] = row["open"] - 0.2
        row["ask_open"] = row["open"] + 0.2
        row["spread_open"] = 0.4
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "time", "open", "high", "low", "close",
            "bid_open", "ask_open", "spread_open",
        ])
        writer.writeheader()
        writer.writerows(data)

    candles, _ = bt._fetch_csv_snapshot(str(path))
    assert candles[0]["spread_open"] == 0.4
    assert round(candles[0]["ask_open"] - candles[0]["bid_open"], 8) == 0.4

    def one_signal(candles, indicators, index):
        return 1 if index == 30 else 0

    def ten_point_stop(candles, indicators, index, direction, entry, atr):
        return entry - 10.0, entry + 20.0

    result = bt.run_backtest(
        symbol="XAUUSD", timeframe="1m", strategy="MALAYSIAN_SNR",
        data_provider="csv", data_path=str(path), data_timeframe="1m",
        entry_mode="next_open", max_hold=1,
        signal_overrides={"MALAYSIAN_SNR": one_signal},
        sltp_overrides={"MALAYSIAN_SNR": ten_point_stop},
        spread_field="spread_open", spread_multiplier=1.0,
        commission_per_lot=5.0,
        tick_size=0.01, tick_value_per_lot=1.0,
    )

    leg = result["trade_list"][0]["leg_risks"][0]
    assert leg["spread_price"] == 0.4
    assert leg["spread_r"] == 0.04
    assert leg["commission_lot_r"] == 0.005
    assert leg["r_net"] == round(leg["r_gross"] - 0.045, 6)

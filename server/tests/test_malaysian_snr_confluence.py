from copy import deepcopy
from datetime import datetime, timedelta
import sys

sys.path.insert(0, "server")

from research_scripts.malaysian_snr_confluence import (  # noqa: E402
    TrendlineConfluenceConfig,
    directional_engulfing,
    find_trendline_confluence,
)
from research_scripts.malaysian_snr_v2 import (  # noqa: E402
    MalaysianSNRV2Config,
    MalaysianSNRV2Signal,
    signal_indices,
)


def _bar(i, open_, high, low, close):
    timestamp = datetime(2026, 1, 5) + timedelta(minutes=15 * i)
    return {
        "time": timestamp.strftime("%Y-%m-%d %H:%M"),
        "open": float(open_), "high": float(high),
        "low": float(low), "close": float(close),
    }


def _sell_qmx_drawing():
    # Body-bullish resistance anchors at 2 and 6 project to QML=106 at 10.
    return [
        _bar(0, 104.0, 105.2, 103.8, 105.0),
        _bar(1, 107.0, 108.2, 106.5, 108.0),
        _bar(2, 107.0, 110.2, 106.8, 110.0),
        _bar(3, 107.0, 107.2, 105.8, 106.0),
        _bar(4, 105.0, 105.4, 104.6, 105.2),
        _bar(5, 105.5, 106.2, 105.0, 106.0),
        _bar(6, 105.0, 108.2, 104.8, 108.0),
        _bar(7, 105.5, 105.8, 104.8, 105.0),
        _bar(8, 104.5, 104.9, 104.0, 104.3),
        _bar(9, 104.8, 105.5, 104.6, 105.4),
        _bar(10, 106.2, 106.4, 104.0, 104.4),
    ]


def test_body_trendline_qmx_matches_third_equally_spaced_sell_contact():
    candles = _sell_qmx_drawing()
    result = find_trendline_confluence(
        candles, 10, -1, level=106.0, atr=1.0,
        config=TrendlineConfluenceConfig(
            spacing_tolerance=0.1, price_tolerance_atr=0.1),
        require_engulfing=True,
    )

    assert result is not None
    assert result["kind"] == "resistance"
    assert result["anchor_a_i"] == 2
    assert result["anchor_b_i"] == 6
    assert result["line_at_signal"] == 106.0
    assert result["spacing_ratio"] == 1.0
    assert result["engulfing"] is True


def test_close_through_body_trendline_invalidates_qmx():
    candles = _sell_qmx_drawing()
    candles[7] = _bar(7, 107.0, 108.2, 106.8, 108.0)

    assert find_trendline_confluence(
        candles, 10, -1, level=106.0, atr=1.0,
        config=TrendlineConfluenceConfig(
            spacing_tolerance=0.1, price_tolerance_atr=0.1),
        require_engulfing=True,
    ) is None


def test_qmx_is_causal_and_ignores_future_mutation():
    candles = _sell_qmx_drawing()
    config = TrendlineConfluenceConfig(
        spacing_tolerance=0.1, price_tolerance_atr=0.1)
    before = find_trendline_confluence(
        candles, 10, -1, 106.0, 1.0, config, True)
    mutated = deepcopy(candles) + [
        _bar(11, 200.0, 300.0, 1.0, 2.0),
        _bar(12, 2.0, 400.0, 1.0, 350.0),
    ]
    after = find_trendline_confluence(
        mutated, 10, -1, 106.0, 1.0, config, True)

    assert before == after


def test_qmx_requires_directional_body_engulfing():
    candles = _sell_qmx_drawing()
    candles[10] = _bar(10, 105.8, 106.4, 104.8, 105.0)

    assert directional_engulfing(candles, 10, -1) is False
    assert find_trendline_confluence(
        candles, 10, -1, 106.0, 1.0,
        TrendlineConfluenceConfig(
            spacing_tolerance=0.1, price_tolerance_atr=0.1),
        require_engulfing=True,
    ) is None


def _confirmed_fixture():
    return [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.0, 99.9, 101.8),
        _bar(2, 101.0, 101.5, 100.7, 101.2),
        _bar(3, 100.3, 101.1, 99.9, 100.9),
        _bar(4, 101.0, 102.4, 100.9, 102.3),
        _bar(5, 102.2, 102.5, 101.96, 102.35),
    ]


def _qmx_engine():
    return MalaysianSNRV2Signal(MalaysianSNRV2Config(
        base_minutes=15, setup_minutes=15,
        entry_family="classic", confirmation="breakout_pullback",
        confluence_mode="qmx", atr_period=2,
        line_buffer_atr=0.0, wick_fraction=0.1,
        structure_lookback=2, pullback_tolerance_atr=0.05,
    ))


def test_qmx_mode_is_a_real_gate(monkeypatch):
    candles = _confirmed_fixture()
    indicators = {"atr": [1.0] * len(candles)}
    monkeypatch.setattr(
        "research_scripts.malaysian_snr_v2.find_trendline_confluence",
        lambda *args, **kwargs: None,
    )
    filtered = _qmx_engine()
    assert list(signal_indices(filtered, candles, indicators)) == []
    assert filtered.census(candles, indicators)["QMX_FILTERED"] == 1

    monkeypatch.setattr(
        "research_scripts.malaysian_snr_v2.find_trendline_confluence",
        lambda *args, **kwargs: {"engulfing": True},
    )
    passed = _qmx_engine()
    assert list(signal_indices(passed, candles, indicators)) == [5]
    assert passed.census(candles, indicators)["QMX_CONFLUENCE"] == 1

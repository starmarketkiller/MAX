"""Source-contract tests for the Malaysian SNR V2 state machine."""

from datetime import datetime, timedelta
import sys

import pytest

sys.path.insert(0, "server")

from research_scripts.malaysian_snr_v2 import (  # noqa: E402
    MalaysianSNRV2Config,
    MalaysianSNRV2Signal,
    signal_indices,
    variant_configs,
)


def _bar(i, o, h, l, c, minutes=60):
    ts = datetime(2026, 1, 5) + timedelta(minutes=minutes * i)
    return {"time": ts.strftime("%Y-%m-%d %H:%M"), "open": float(o),
            "high": float(h), "low": float(l), "close": float(c)}


def _ind(n):
    return {"atr": [1.0] * n}


def _engine(family="classic", confirmation="direct", **overrides):
    params = {
        "base_minutes": 60, "setup_minutes": 60,
        "entry_family": family, "confirmation": confirmation,
        "atr_period": 2, "line_buffer_atr": 0.0,
        "minimum_line_buffer": 0.0, "wick_fraction": 0.10,
        "momentum_atr": 0.75, "momentum_body_fraction": 0.50,
        "structure_lookback": 2, "pullback_tolerance_atr": 0.05,
    }
    params.update(overrides)
    return MalaysianSNRV2Signal(MalaysianSNRV2Config(**params))


def test_variants_keep_families_and_entry_modes_separate():
    assert tuple(variant_configs()) == (
        "classic_direct", "gap_direct", "flip_direct",
        "classic_confirmed", "gap_confirmed", "flip_confirmed",
    )


def test_creation_candle_cannot_touch_its_own_close_open_line():
    candles = [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.2, 99.9, 102),  # V support created at close
        _bar(2, 101.0, 101.5, 100.6, 101.4),
        _bar(3, 100.4, 101.3, 99.9, 101.1),  # later wick rejection
    ]
    engine = _engine()

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [3]


def test_invalid_body_touch_does_not_block_later_second_wick_rejection():
    candles = [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.2, 99.9, 102),
        _bar(2, 101.0, 101.5, 100.6, 101.4),
        _bar(3, 99.95, 100.8, 99.8, 100.5),  # body intersects: invalid
        _bar(4, 101.0, 101.4, 100.7, 101.2),  # leave zone
        _bar(5, 100.3, 101.2, 99.9, 101.0),   # second touch, wick-only
    ]
    engine = _engine()

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [5]
    stats = engine.census(candles, _ind(len(candles)))
    assert stats["BODY_TOUCH"] >= 1
    assert stats["TOUCH_2"] >= 1


def test_full_body_break_creates_flip_and_later_retest_signal():
    candles = [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.2, 99.9, 102),  # classic support
        _bar(2, 101.0, 101.4, 100.7, 101.2),
        _bar(3, 99.7, 99.8, 99.2, 99.4),     # body wholly below -> flip
        _bar(4, 99.5, 99.8, 99.1, 99.3),
        _bar(5, 99.7, 100.1, 99.0, 99.2),    # wick retest as resistance
    ]
    engine = _engine("flip")

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [5]
    assert engine.signal(candles, _ind(len(candles)), 5) == -1
    assert engine.census(candles, _ind(len(candles)))["ZONE_FLIPPED"] >= 1


def test_confirmation_requires_rejection_break_and_later_pullback():
    candles = [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.0, 99.9, 101.8),   # support creation
        _bar(2, 101.0, 101.5, 100.7, 101.2),
        _bar(3, 100.3, 101.1, 99.9, 100.9), # rejection; prior high 102
        _bar(4, 101.0, 102.4, 100.9, 102.3), # break above 102
        _bar(5, 102.2, 102.5, 101.96, 102.35), # pullback to 102 then reject
    ]
    engine = _engine(confirmation="breakout_pullback")

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [5]
    stats = engine.census(candles, _ind(len(candles)))
    assert stats["CONFIRM_ARMED"] >= 1
    assert stats["STRUCTURE_BREAK"] >= 1
    assert stats["PULLBACK_CONFIRMED"] >= 1
    assert stats["QML_CONFIRMED"] >= 1


def test_h4_setup_is_not_available_before_last_h1_bar_closes():
    candles = [
        _bar(0, 101.0, 101.2, 100.6, 100.8),
        _bar(1, 100.8, 101.0, 100.3, 100.5),
        _bar(2, 100.5, 100.7, 100.0, 100.2),
        _bar(3, 100.2, 100.4, 99.8, 100.0),  # first H4 bearish closes
        _bar(4, 100.0, 100.6, 99.9, 100.4),
        _bar(5, 100.4, 101.0, 100.3, 100.8),
        _bar(6, 100.8, 101.5, 100.7, 101.3),
        _bar(7, 101.3, 102.1, 101.2, 102.0), # second H4 bullish closes
        _bar(8, 100.3, 101.0, 99.9, 100.8), # first eligible H1 touch
    ]
    engine = _engine(setup_minutes=240)

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [8]


@pytest.mark.parametrize("base_minutes,setup_minutes,bucket_size", [
    (15, 60, 4),
    (5, 30, 6),
    (1, 15, 15),
])
def test_low_timeframe_setup_closes_before_execution_touch(
        base_minutes, setup_minutes, bucket_size):
    candles = []
    for i in range(bucket_size):
        start = 101.0 - i / bucket_size
        end = 101.0 - (i + 1) / bucket_size
        candles.append(_bar(
            i, start, start + 0.1, end - 0.1, end,
            minutes=base_minutes))
    for offset in range(bucket_size):
        i = bucket_size + offset
        start = 100.0 + 2.0 * offset / bucket_size
        end = 100.0 + 2.0 * (offset + 1) / bucket_size
        candles.append(_bar(
            i, start, end + 0.1, start - 0.1, end,
            minutes=base_minutes))
    touch_i = 2 * bucket_size
    candles.append(_bar(
        touch_i, 100.3, 101.0, 99.9, 100.8,
        minutes=base_minutes))
    engine = MalaysianSNRV2Signal(MalaysianSNRV2Config(
        base_minutes=base_minutes,
        setup_minutes=setup_minutes,
        entry_family="classic",
        confirmation="direct",
        atr_period=2,
        line_buffer_atr=0.0,
        wick_fraction=0.10,
    ))

    assert list(signal_indices(engine, candles, _ind(len(candles)))) == [touch_i]


def test_structural_stop_uses_original_touch_extreme():
    candles = [
        _bar(0, 101, 101.2, 99.8, 100),
        _bar(1, 100, 102.2, 99.9, 102),
        _bar(2, 101.0, 101.5, 100.6, 101.4),
        _bar(3, 100.4, 101.3, 99.7, 101.1),
    ]
    engine = _engine(stop_buffer_atr=0.1)
    engine.signal(candles, _ind(len(candles)), 3)
    sl, tp = engine.sltp(2.0)(candles, _ind(len(candles)), 3, 1, 101.2, 1.0)

    assert sl == pytest.approx(99.6)
    assert tp == pytest.approx(104.4)

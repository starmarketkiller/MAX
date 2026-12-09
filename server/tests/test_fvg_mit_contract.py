import pytest
"""Timing causale del base FVG_MIT e separazione dal path NXR."""
from pathlib import Path
import sys

sys.path.insert(0, "server")
import backtest as bt


ROOT = Path(__file__).resolve().parents[2]


def _bar(open_, high, low, close):
    return {"time": "2026-01-01 00:00", "open": open_, "high": high,
            "low": low, "close": close}


def _bull_fixture():
    candles = [
        _bar(110.0, 112.0, 110.0, 111.0),  # i-6: low=110
        _bar(108.0, 109.0, 107.0, 108.5),
        _bar(104.0, 105.0, 103.0, 104.5),  # i-4: high=105
        _bar(106.0, 107.0, 104.0, 105.0),
        _bar(106.0, 108.0, 105.0, 107.0),
        _bar(107.0, 109.0, 106.0, 108.0),
        # La barra di rigetto NON tocca [105,110]. Questo non deve piu'
        # bloccare il segnale chiuso: il BID appartiene alla D1 seguente.
        _bar(111.0, 114.0, 110.5, 113.0),
        _bar(108.0, 111.0, 106.0, 109.0),
    ]
    ind = {"atr": [1.0] * len(candles)}
    return candles, ind


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_closed_rejection_and_next_entry_quote_are_separate_events():
    candles, ind = _bull_fixture()
    assert bt.sig_fvg_mit(candles, ind, 6) == 1
    assert bt._fvg_mit_entry_gate(candles, ind, 6, 1, 108.0)
    assert not bt._fvg_mit_entry_gate(candles, ind, 6, 1, 111.0)


def test_entry_gate_is_evaluated_at_next_open_without_signal_lookahead(monkeypatch):
    candles = []
    for i in range(80):
        open_ = 105.0 if i == 21 else 100.0
        ts = f"2026-01-{1 + i // 24:02d} {i % 24:02d}:00"
        candles.append({"time": ts, "open": open_, "high": open_ + 1.0,
                        "low": open_ - 1.0, "close": open_})
    seen = []

    def signal(c, ind, i):
        return 1 if i == 20 else 0

    def gate(c, ind, i, direction, entry):
        seen.append((i, direction, entry))
        return entry == 105.0

    monkeypatch.setattr(bt, "_fetch_real", lambda *a, **k: (candles, "fixture"))
    result = bt.run_backtest(
        strategy="MACD", timeframe="1d", require_real_data=True,
        signal_overrides={"MACD": signal},
        entry_gate_overrides={"MACD": gate}, entry_mode="next_open",
        max_hold=1)

    assert seen == [(20, 1, 105.0)]
    assert result["trades"] == 1
    assert result["trade_list"][0]["openTime"] == "2026-01-01 21:00"


def test_nxr_path_is_distinct_and_base_fallback_remains_compilable():
    pack = (ROOT / "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh").read_text(
        encoding="utf-8")
    assert "if(!InpNXR_Enable) return NXS_Strat_FVG_Mitigation();" in pack
    assert "InpNXR_TriggerTF              = PERIOD_M15" in pack
    assert "NXR_ScanContextTF(InpTFEntry" in pack
    assert "NXR_ScanContextTF(InpTFMedium" in pack


@pytest.mark.xfail(strict=True, reason='INCOMPATIBLE_POLICY d8 vs candidato (MASTER-UNIFICATION-01): d8 nega la strategia in NXS_StrategyProfiles; il candidato la governa con InpStrat_X + EdgeBook. Decisione PENDING_OWNER_DECISION, vedi STRATEGY_CONFLICT_RECONCILIATION.md. Test d8 preservato.')
def test_failed_validation_is_disabled_and_pine_uses_next_d1_limit():
    profiles = (ROOT / "MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh").read_text(
        encoding="utf-8")
    pine = (ROOT / "pinescript/NEXUS_FVG_MIT.pine").read_text(encoding="utf-8")
    assert 'if(name == "FVG_MIT")      return false;' in profiles
    assert "h2 = high[4]" in pine
    assert "h0 = high[6]" in pine
    assert 'stop=bullLo, limit=entryPx' in pine
    assert 'stop=bearHi, limit=entryPx' in pine
    assert 'strategy.cancel("Long")' in pine
    assert "NXR ON usa" in pine

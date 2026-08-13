"""Contratto effettivamente compilato e fallback base di OB_MIT."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_nxr_macro_has_explicit_base_fallback_when_pack_is_off():
    pack = (ROOT / "MQL5/Include/NEXUS_v1/NXS_ReusePerformancePack.mqh").read_text(
        encoding="utf-8")
    assert "if(!InpNXR_Enable) return NXS_Strat_OB_Mitigation_Structural();" in pack
    assert "if(!InpNXR_Enable) return NXS_Strat_FVG_Mitigation();" in pack
    assert "if(!InpNXR_Enable) return NXS_Strat_IFVG_Reversal();" in pack
    assert "#define NXS_Strat_OB_Mitigation_Structural   NXR_Strat_OB_Mitigation" in pack


def test_selector_20_calls_ungated_core_and_applies_ob_mit_profile():
    strategies = (ROOT / "MQL5/Include/NEXUS_v1/NXS_Strategies.mqh").read_text(
        encoding="utf-8")
    smc = (ROOT / "MQL5/Include/NEXUS_v1/NXS_Strategies_SMC.mqh").read_text(
        encoding="utf-8")
    block = smc.split("SNXSSignal NXS_Strat_OB_Mitigation_Structural(){", 1)[1]
    block = block.split("// === 5.", 1)[0]

    assert "SNXSSignal NXS_Strat_OrderBlockCore()" in strategies
    assert "!NXS_SelectorAllows(20)" in block
    assert "NXS_Strat_OrderBlockCore()" in block
    assert "NXS_Strat_OrderBlock();" not in block
    assert 's.stratName = "OB_MIT";' in block
    assert block.index('s.stratName = "OB_MIT";') < block.index("NXS_DefaultSLTP(s);")


def test_disabled_order_block_cannot_consume_ob_mit_one_shot_zone():
    strategies = (ROOT / "MQL5/Include/NEXUS_v1/NXS_Strategies.mqh").read_text(
        encoding="utf-8")
    wrapper = strategies.split("SNXSSignal NXS_Strat_OrderBlock(){", 1)[1]
    wrapper = wrapper.split("//------------------------------------ S2", 1)[0]

    assert '!NXS_Profile_Enabled("ORDER_BLOCK")' in wrapper
    assert wrapper.index('!NXS_Profile_Enabled("ORDER_BLOCK")') < wrapper.index(
        "NXS_Strat_OrderBlockCore()")


def test_pine_documents_base_only_and_uses_ob_mit_management():
    pine = (ROOT / "pinescript/NEXUS_OB_MIT.pine").read_text(encoding="utf-8")
    assert 'slMult = input.float(1.5, "SL × ATR (profilo OB_MIT)")' in pine
    assert 'tpMult = input.float(4.0, "TP × ATR (profilo OB_MIT)")' in pine
    assert 'trailMult = input.float(2.5, "Trailing × ATR")' in pine
    assert "invalidatedBuy = close[1] < obBuyLo" in pine
    assert "rejectionBuy = close[1] > open[1]" in pine
    assert "NXR ON richiede test M15/H1" in pine

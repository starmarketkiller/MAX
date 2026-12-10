"""VEGETA 26140134cf / Master Unification: le strategie senza validazione non devono poter essere abilitate per errore.
Caratterizza lo stato REALE dei default nel sorgente MQL5 (non una dichiarazione): nessuna strategia in conflitto d8-vs-candidato
e' abilitata di default (le cinque ereditate dalla base Cursor sono state portate a false per decisione dell'owner)."""
import re
from pathlib import Path

INC = Path(__file__).resolve().parents[2] / "MQL5" / "Include" / "NEXUS_v1"
INPUTS = (INC / "NXS_Inputs.mqh").read_text(encoding="utf-8", errors="replace")
EDGEBOOK = (INC / "NXS_EdgeBook.mqh").read_text(encoding="utf-8", errors="replace")

CONFLICT_FLAGS = {  # strategia -> nome del flag di input
    "BB_SQUEEZE": "InpStrat_BB_SQUEEZE", "BJORGUM": "InpStrat_BJORGUM", "DISP_REBAL": "InpUseStrat_DispRebal", "FVG_CONT": "InpStrat_FVG_CONT",
    "FVG_MIT": "InpStrat_FVG_Mit", "ICHIMOKU": "InpStrat_ICHIMOKU", "IFVG": "InpStrat_IFVG", "LIQ_SWEEP": "InpStrat_LIQ_SWEEP",
    "LONDON_BO": "InpStrat_LONDON_BO", "MALAYSIAN_SNR": "InpStrat_MalaysianSNR", "OB_MIT": "InpStrat_OB_Mit", "ORDER_BLOCK": "InpStrat_ORDER_BLOCK",
    "OTE_CONT": "InpStrat_OTE_Cont", "RANGE_FADE": "InpUseStrat_RangeFade", "SAR": "InpStrat_SAR"}
# ereditati da cursor/ai-dev-engine-v1-a146 (verificato con git show): NON introdotti dal candidato, politica da decidere (owner)
DIVERGED_TO_FALSE = {"ICHIMOKU", "LONDON_BO", "ORDER_BLOCK", "OTE_CONT", "SAR"}  # base Cursor = true; false per decisione owner 2026-12-10


def _default(flag):
    m = re.search(r"^input\s+bool\s+%s\s*=\s*(true|false)" % re.escape(flag), INPUTS, re.M)
    assert m, "flag non trovato: " + flag
    return m.group(1) == "true"


def test_no_conflict_strategy_defaults_on():
    on = {s for s, f in CONFLICT_FLAGS.items() if _default(f)}
    assert on == set(), sorted(on)


def test_intentional_divergence_from_cursor_base_is_documented():
    for s in DIVERGED_TO_FALSE:
        line = [l for l in INPUTS.splitlines() if re.match(r"input\s+bool\s+%s\s*=" % re.escape(CONFLICT_FLAGS[s]), l)][0]
        assert "MU-DIVERGENZA" in line and "= false" in line.replace("  ", " ") or "=false" in line.replace(" ", ""), line


def test_failed_and_defect_blocked_strategies_stay_denied_outside_research_override():
    block = EDGEBOOK[EDGEBOOK.index("IsHardDenied"):EDGEBOOK.index("DenyReason")]
    for name in ("MACD", "RSI_DIV", "CRT", "BB_SQUEEZE", "TSI", "SH_BMS_RTO", "SH_BMS_RTO_V2", "SILVER_BULLET"):
        assert '"%s"' % name in block


def test_elliott_and_disp_rebal_are_off_by_default():
    assert not _default("InpUseStrat_Elliott") and not _default("InpUseStrat_DispRebal")


def test_research_override_is_not_a_bare_flag():
    assert "if(InpResearchMode) return true;" not in EDGEBOOK

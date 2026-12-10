"""Pure-Python mirror of NXS_EdgeBook allow / deny rules."""
from __future__ import annotations

SHORTLIST = {
    "FVG_CONT",
    "LIQ_SWEEP",
    "ORDER_BLOCK",
    "BREAKOUT_ACC",
    "Z_SCORE_BREAKOUT",
    "EMA_PULLBACK",
}

HARD_DENIED = {
    "MACD",
    "RSI_DIV",
    "CRT",
    "BB_SQUEEZE",
    "TSI",
    "SH_BMS_RTO",
    "SH_BMS_RTO_V2",
    "SILVER_BULLET",
}


def research_override(*, research: bool, account_mode: str, demo_authorized: bool = False) -> bool:
    """Mirror of NXS_EdgeBook_ResearchOverrideAllowed (VEGETA 26140134cf)."""
    if not research:
        return False
    if account_mode == "TESTER":
        return True
    if account_mode == "DEMO":
        return demo_authorized
    return False  # LIVE, CONTEST, UNKNOWN, anything unrecognised


def allows(name: str, *, book_mode: str, research: bool,
           account_mode: str = "TESTER", demo_authorized: bool = False) -> bool:
    if research_override(research=research, account_mode=account_mode, demo_authorized=demo_authorized):
        return True
    if book_mode == "EDGE_SHORTLIST":
        return name in SHORTLIST
    return name not in HARD_DENIED


def test_shortlist_matrix():
    for name in SHORTLIST:
        assert allows(name, book_mode="EDGE_SHORTLIST", research=False)
    assert not allows("MACD", book_mode="EDGE_SHORTLIST", research=False)
    assert not allows("SAR", book_mode="EDGE_SHORTLIST", research=False)
    assert not allows("STRUCT_REACT", book_mode="EDGE_SHORTLIST", research=False)


def test_full_hard_deny_matrix():
    assert not allows("MACD", book_mode="FULL", research=False)
    assert not allows("SILVER_BULLET", book_mode="FULL", research=False)
    assert allows("SAR", book_mode="FULL", research=False)
    assert allows("FVG_CONT", book_mode="FULL", research=False)


def test_research_bypasses_book():
    assert allows("MACD", book_mode="EDGE_SHORTLIST", research=True)
    assert allows("TSI", book_mode="FULL", research=True)


def test_mql_header_lists_match_python_mirror():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2]
        / "MQL5"
        / "Include"
        / "NEXUS_v1"
        / "NXS_EdgeBook.mqh"
    ).read_text(encoding="utf-8")
    for name in SHORTLIST | HARD_DENIED:
        assert f'"{name}"' in text


def test_collect_raw_every_push_is_book_gated():
    import re
    from pathlib import Path

    ea = (
        Path(__file__).resolve().parents[2]
        / "MQL5"
        / "Experts"
        / "NEXUS_EA_v2.mq5"
    ).read_text(encoding="utf-8")
    start = ea.index("int NXS_CollectRaw(")
    end = ea.index("if(InpUseStrategyProfiles)", start)
    body = ea[start:end]
    pushes = re.findall(r"out\[n\+\+\]\s*=\s*NXS_Strat_\w+", body)
    assert len(pushes) >= 40
    for line in body.splitlines():
        if "out[n++] = NXS_Strat_" not in line and "out[n++]=NXS_Strat_" not in line:
            continue
        assert "NXS_EdgeBook_Allows(" in line, line


def test_common_exposure_preflight_is_book_gated():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2]
        / "MQL5"
        / "Include"
        / "NEXUS_v1"
        / "NXS_Execution.mqh"
    ).read_text(encoding="utf-8")
    assert "NXS_StrategyKnown(stratName) && !NXS_EdgeBook_Allows(stratName)" in text
    assert "GATE_EDGE_BOOK" in text
    # Invariant still present after the book insert.
    assert "NXS_RS_BlockEntry" in text
    assert "NXS_AccountGuard_EntryAllowed" in text


def test_data_collection_path_is_book_gated():
    from pathlib import Path

    ea = (
        Path(__file__).resolve().parents[2]
        / "MQL5"
        / "Experts"
        / "NEXUS_EA_v2.mq5"
    ).read_text(encoding="utf-8")
    start = ea.index("=== MODALITÀ RACCOLTA DATI")
    end = ea.index("NXS_SafeBuy(dlots", start)
    dc = ea[start:end]
    assert "NXS_EdgeBook_Allows(s.stratName)" in dc
    assert "GATE_EDGE_BOOK" in dc


DENIED_NAMES = sorted(HARD_DENIED)


def test_research_override_only_in_tester_or_authorized_demo():
    for name in DENIED_NAMES:
        assert allows(name, book_mode="FULL", research=True, account_mode="TESTER")
        assert not allows(name, book_mode="FULL", research=True, account_mode="DEMO")
        assert allows(name, book_mode="FULL", research=True, account_mode="DEMO", demo_authorized=True)


def test_research_never_overrides_real_contest_or_unknown_accounts():
    for mode in ("LIVE", "CONTEST", "UNKNOWN", "", "garbage"):
        for authorized in (False, True):
            for name in DENIED_NAMES:
                assert not allows(name, book_mode="FULL", research=True, account_mode=mode,
                                  demo_authorized=authorized), (mode, authorized, name)
            assert not allows("SAR", book_mode="EDGE_SHORTLIST", research=True, account_mode=mode,
                              demo_authorized=authorized)


def test_research_off_never_overrides_anywhere():
    for mode in ("TESTER", "DEMO", "LIVE"):
        assert not allows("MACD", book_mode="FULL", research=False, account_mode=mode, demo_authorized=True)


def test_mql_source_gates_override_on_account_mode():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "MQL5" / "Include" / "NEXUS_v1"
    eb = (root / "NXS_EdgeBook.mqh").read_text(encoding="utf-8")
    assert "if(InpResearchMode) return true;" not in eb
    assert "NXS_EdgeBook_ResearchOverrideAllowed()" in eb and "NXS_AccountModeName()" in eb
    assert 'mode == "TESTER"' in eb and "InpResearchDemoAuthorized" in eb
    assert "InpResearchDemoAuthorized" in (root / "NXS_Inputs.mqh").read_text(encoding="utf-8")
    assert "input bool     InpResearchDemoAuthorized = false;" in (root / "NXS_Inputs.mqh").read_text(encoding="utf-8")

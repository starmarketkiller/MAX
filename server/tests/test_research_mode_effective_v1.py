"""F01 (VEGETA 24fbb850e7): ResearchMode e' effettivo solo se l'ambiente lo autorizza - su TUTTA la modalita', non solo
sull'override delle strategie negate. Specchio Python della logica MQL5 + scansione strutturale dei sorgenti."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "MQL5"
INC = ROOT / "Include" / "NEXUS_v1"


def env_allowed(mode: str, demo_authorized: bool) -> bool:
    """Specchio di NXS_ResearchEnvAllowed()."""
    if mode == "TESTER":
        return True
    if mode == "DEMO":
        return demo_authorized
    return False  # LIVE, CONTEST, UNKNOWN


def effective(requested: bool, mode: str, demo_authorized: bool) -> bool:
    """Specchio di NXS_ResearchModeEffective()."""
    return requested and env_allowed(mode, demo_authorized)


def preflight_ok(requested: bool, mode: str, demo_authorized: bool) -> bool:
    """Specchio della guardia iniziale di NXS_ResearchPreflight(): rifiuto, non downgrade silenzioso."""
    return not (requested and not env_allowed(mode, demo_authorized))


# ---- tabella di verita' (positivi)
def test_tester_always_allowed():
    for demo in (False, True):
        assert effective(True, "TESTER", demo) and preflight_ok(True, "TESTER", demo)


def test_demo_only_with_explicit_authorization():
    assert effective(True, "DEMO", True) and preflight_ok(True, "DEMO", True)


# ---- negativi
@pytest.mark.parametrize("mode", ["LIVE", "CONTEST", "UNKNOWN", "", "real", "demo "])
@pytest.mark.parametrize("demo", [False, True])
def test_live_contest_unknown_always_denied_even_with_demo_flag(mode, demo):
    assert not effective(True, mode, demo)
    assert not preflight_ok(True, mode, demo)


def test_demo_without_authorization_denied_and_init_refused():
    assert not effective(True, "DEMO", False) and not preflight_ok(True, "DEMO", False)


@pytest.mark.parametrize("mode", ["TESTER", "DEMO", "LIVE", "CONTEST", "UNKNOWN"])
def test_flag_off_never_effective_and_never_blocks_init(mode):
    assert not effective(False, mode, True) and preflight_ok(False, mode, True)


def test_environment_change_drops_the_mode_without_restart():
    # Tester/demo autorizzato -> conto LIVE: la stessa chiamata passa da effettivo a non effettivo.
    assert effective(True, "DEMO", True) and not effective(True, "LIVE", True)


# ---- sorgenti MQL5
def _src(name):
    return (INC / name).read_text(encoding="utf-8", errors="replace")


def _code_lines(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"//.*$", "", line)
        code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', code)   # ignora il flag citato in stringhe di log
        out.append((n, code))
    return out


def test_is_research_mode_delegates_to_the_environment_check():
    g = _src("NXS_Globals.mqh")
    assert re.search(r"bool\s+NXS_IsResearchMode\(\)\s*\{\s*return\s+NXS_ResearchModeEffective\(\)\s*;", g)
    assert not re.search(r"NXS_IsResearchMode\(\)\s*\{\s*return\s+InpResearchMode", g)


def test_effective_function_uses_the_account_mode_and_demo_authorization():
    e = _src("NXS_EdgeBook.mqh")
    m = re.search(r"bool NXS_ResearchEnvAllowed\(\)\{(.*?)\n\}", e, re.S)
    assert m, "NXS_ResearchEnvAllowed assente"
    body = m.group(1)
    assert 'NXS_AccountModeName()' in body and '"TESTER"' in body and "InpResearchDemoAuthorized" in body
    assert "return false" in body                      # LIVE/CONTEST/UNKNOWN: fail-closed
    eff = re.search(r"bool NXS_ResearchModeEffective\(\)\{(.*?)\n\}", e, re.S).group(1)
    assert "if(!InpResearchMode) return false" in eff and "NXS_ResearchEnvAllowed()" in eff
    assert re.search(r"bool NXS_EdgeBook_ResearchOverrideAllowed\(\)\{\s*return NXS_ResearchModeEffective\(\);", e)


def test_raw_flag_is_read_only_in_whitelisted_places():
    """Nessun uso del flag grezzo fuori da: dichiarazione, funzione effettiva, guardia del preflight, telemetria 'richiesto'."""
    allowed = {("NXS_Inputs.mqh", "input bool"), ("NXS_EdgeBook.mqh", "if(!InpResearchMode) return false"),
               ("NXS_ResearchMode.mqh", "if(InpResearchMode && !NXS_ResearchEnvAllowed())"),
               ("NXS_WebBridge.mqh", "(InpResearchMode ? ")}
    offenders = []
    for f in sorted(INC.glob("*.mqh")) + [ROOT / "Experts" / "NEXUS_EA_v2.mq5"]:
        t = f.read_text(encoding="utf-8", errors="replace")
        for n, code in _code_lines(t):
            if re.search(r"\bInpResearchMode\b", code) and not any(f.name == a and k in code for a, k in allowed):
                offenders.append((f.name, n, code.strip()))
    assert offenders == [], offenders


def test_preflight_rejects_unauthorized_environment_before_anything_else():
    r = _src("NXS_ResearchMode.mqh")
    i_guard = r.index("if(InpResearchMode && !NXS_ResearchEnvAllowed())")
    i_early = r.index("if(!NXS_IsResearchMode()) return true;")
    assert i_guard < i_early
    block = r[i_guard:i_early]
    assert "return false" in block and "[RESEARCH][FATAL]" in block


def test_oninit_fails_when_preflight_fails_and_ontick_rechecks():
    ea = (ROOT / "Experts" / "NEXUS_EA_v2.mq5").read_text(encoding="utf-8", errors="replace")
    assert re.search(r"if\(!NXS_ResearchPreflight\(\)\)\{.*?return INIT_FAILED;", ea, re.S)
    assert re.search(r"void OnTick\(\)\{\s*NXS_ResearchModeEffective\(\);", ea)


def test_protections_and_risk_consult_the_effective_function_only():
    for name in ("NXS_Protections.mqh", "NXS_Risk.mqh", "NXS_RiskShield.mqh", "NXS_Execution.mqh", "NXS_Management.mqh"):
        t = _src(name)
        assert "NXS_IsResearchMode()" in t and not re.search(r"\bInpResearchMode\b", "\n".join(c for _n, c in _code_lines(t))), name


def test_research_does_not_weaken_riskshield_or_sizing_by_default():
    rs = _src("NXS_RiskShield.mqh")
    # il RiskShield si salta solo con ResearchMode effettivo E opt-in esplicito
    assert len(re.findall(r"NXS_IsResearchMode\(\)\s*&&\s*!InpResearchUseRiskShield", rs)) >= 2
    inp = _src("NXS_Inputs.mqh")
    for k in ("InpResearchUseRiskShield", "InpResearchUseESL", "InpResearchUseTotalDD", "InpResearchUseDPT", "InpResearchUseDailyDD", "InpResearchUseRuin"):
        assert re.search(r"input bool\s+%s\s*=\s*(true|false);" % k, inp), k


def test_telemetry_reports_effective_state_and_requested_separately():
    w = _src("NXS_WebBridge.mqh")
    m = re.search(r'\\"research\\":%s,\\"researchRequested\\":%s\}",\s*\n\s*mode, \((.*?) \? "true" : "false"\), \((.*?) \? "true" : "false"\)\);', w)
    assert m, "formato telemetria atteso assente"
    assert m.group(1) == "NXS_ResearchModeEffective()" and m.group(2) == "InpResearchMode"

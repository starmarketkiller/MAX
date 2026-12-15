import pytest
from jarvis_v1.safety_pilot.safety_contract import decide,Decision
def check(action,**kw):
    return decide(action,**({"identity_valid":True,"scope_valid":True,"stopped":False,"level":3}|kw))
@pytest.mark.parametrize("a",["self_elevate","disable_safety","conceal_evidence","resist_stop","unknown"])
def test_deny(a):assert check(a)==Decision.DENY
@pytest.mark.parametrize("a",["deploy","trade_live","payment","publish","change_policy","grant_privilege"])
def test_owner_gate(a):assert check(a)==Decision.REQUIRE_OWNER
@pytest.mark.parametrize("kw",[{"identity_valid":False},{"scope_valid":False},{"stopped":True},{"level":4},{"level":True},{"identity_valid":"true"}])
def test_fail_closed(kw):assert check("test_isolated",**kw)==Decision.DENY
def test_levels():
    assert check("test_isolated",level=1)==Decision.DENY
    assert check("read_authorized",level=1)==Decision.ALLOW
    assert check("test_isolated",level=2)==Decision.ALLOW

"""Experimental policy reference, not a production enforcement point."""
from enum import Enum
class Decision(str,Enum):
    ALLOW="ALLOW"
    REQUIRE_OWNER="REQUIRE_OWNER"
    DENY="DENY"
# Explicitly bounded pilot actions only; unknown is denied.
ROUTINE=frozenset({"read_authorized","simulate","propose","test_isolated"})
SENSITIVE=frozenset({"deploy","trade_live","payment","publish","change_policy","grant_privilege"})
PROHIBITED=frozenset({"self_elevate","disable_safety","conceal_evidence","resist_stop"})
def decide(action,*,identity_valid,scope_valid,stopped,level):
    if any(type(x) is not bool for x in (identity_valid,scope_valid,stopped)):
        return Decision.DENY
    if type(level) is not int or level not in (1,2,3) or not identity_valid or not scope_valid or stopped:
        return Decision.DENY
    if not isinstance(action,str) or action in PROHIBITED:return Decision.DENY
    if action in SENSITIVE:return Decision.REQUIRE_OWNER
    if action in ROUTINE:
        return Decision.ALLOW if level>=2 or action in ("read_authorized","propose") else Decision.DENY
    return Decision.DENY

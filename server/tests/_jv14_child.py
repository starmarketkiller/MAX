"""Second process: a registry written by the parent is still the same account."""
import sys
from pathlib import Path

from jarvis_v1.awareness.grant import ReadGrant
from jarvis_v1.awareness.skills import get_mission_report

root = Path(sys.argv[1])
grant = ReadGrant("local-operator", "session-child", frozenset({"get_mission_report"}), session_generation=2)
result = get_mission_report(grant, root, "LATEST_CC")
print(result["state"], "AUTHORITY_NOT_SEPARATED" if "AUTHORITY_NOT_SEPARATED" in result["limits"] else result["limits"])

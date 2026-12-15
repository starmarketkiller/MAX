"""Child process for the multi-process admission tests (not a test module). argv: server_dir root agent mode."""
import hashlib
import hmac
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from jarvis_v1.bridge_admission import Admission, payload  # noqa: E402

root, agent, mode = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
keys = {"a": b"a" * 48, "b": b"b" * 48}
req = dict(agent=agent, method="POST", path="/fixture", timestamp=1000, nonce="fixture-nonce-0001", body=b"{}")
req["signature"] = hmac.new(keys[agent], payload(**req), hashlib.sha256).hexdigest()
if mode == "race":
    deadline = time.monotonic() + 8
    while not (root / "go").exists():
        if time.monotonic() > deadline:
            sys.exit(4)
        time.sleep(0.01)
try:
    Admission(root, keys, lambda: 1000).verify(**req)
except PermissionError as exc:
    if str(exc) != "replay":
        raise
    print("REPLAY_DENIED")
    sys.exit(2)
print("ADMITTED", flush=True)

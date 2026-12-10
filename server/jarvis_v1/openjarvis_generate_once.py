"""One local OpenJarvis generation. No tools, no cloud host, then unload."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import urllib.request

HOST = "http://127.0.0.1:11434"
MODEL = "ministral-3:3b"


def main() -> int:
    if not HOST.startswith("http://127.0.0.1"):
        print(json.dumps({"error": "HOST_NOT_LOOPBACK"}))
        return 2
    request = json.loads(sys.stdin.read() or "{}")
    from openjarvis.core.types import Message, Role
    from openjarvis.engine.ollama import OllamaEngine

    engine = OllamaEngine(host=HOST, timeout=300)
    if not str(engine._host).startswith("http://127.0.0.1"):
        print(json.dumps({"error": "ENGINE_HOST_NOT_LOOPBACK", "host": engine._host}))
        return 2
    started = time.perf_counter()
    result = engine.generate(
        [Message(role=Role.USER, content=request["prompt"])],
        model=MODEL,
        temperature=0,
        max_tokens=int(request.get("num_predict") or 160),
        num_ctx=int(request.get("num_ctx") or 2048),
        think=False,
    )
    wall = round(time.perf_counter() - started, 2)
    released = False
    release_error = None
    try:
        urllib.request.urlopen(urllib.request.Request(
            HOST + "/api/generate",
            data=json.dumps({"model": MODEL, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"}), timeout=30).read()
        released = True
    except Exception as exc:  # noqa: BLE001
        release_error = type(exc).__name__
    print(json.dumps({
        "content": result.get("content") or "",
        "usage": result.get("usage") or {},
        "wall_seconds": wall,
        "host": engine._host,
        "model": result.get("model") or MODEL,
        "released": released,
        "release_error": release_error,
        "posthog_installed": importlib.util.find_spec("posthog") is not None,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())

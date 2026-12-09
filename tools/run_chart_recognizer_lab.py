"""Explicit local synthetic host. Not a production entrypoint or deployment command."""
import argparse
from pathlib import Path
import json
import os
import secrets
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "server"))
from chart_recognizer_bridge import call_worker, DEFAULT_LOCK
from chart_recognizer_lab import create_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", required=True, type=Path)
    ap.add_argument("--build", required=True, type=Path)
    ap.add_argument("--port", type=int, default=19042)
    ap.add_argument("--synthetic-lifecycle-demo", action="store_true", help="Inject a labelled synthetic invalidation, not a recognizer rule")
    a = ap.parse_args()
    runtime = a.runtime.resolve()
    if not runtime.is_relative_to(Path.cwd().resolve()) or not 1024 <= a.port <= 65535 or not (a.build / "index.html").is_file():
        ap.error("Use a private runtime within the current isolated workspace and an existing local build")
    runtime.mkdir(parents=True, exist_ok=True)
    code = secrets.token_urlsafe(32)
    activation = runtime / "SYNTHETIC_ACTIVATION.json"
    activation.write_text(json.dumps({"code": code, "scope": "LOCAL_SYNTHETIC_ONLY"}), encoding="utf-8")
    os.chmod(activation, 0o600)
    fixture = call_worker({"operation": "fixture"}, DEFAULT_LOCK)
    event = None
    if a.synthetic_lifecycle_demo:
        raw = call_worker({"operation": "recognize", "m1": fixture["m1"], "minutes": 15, "tf": "M15"})["batches"][0]["raw"][0]
        event = {"id": raw["structure_id"], "at": raw["valid_from"] + 60000}
        (runtime / "SYNTHETIC_LIFECYCLE_EVENT.json").write_text(json.dumps(event), encoding="utf-8")
    origin = f"http://127.0.0.1:{a.port}"
    app = create_app(runtime / "lab.sqlite", code, origin=origin, build=a.build, fixture=fixture, lifecycle_fixture=event)
    print(f"LOCAL SYNTHETIC LAB: {origin}/app/chart. Activation file: {activation}. No production services.", flush=True)
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=a.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()

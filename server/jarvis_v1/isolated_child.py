"""Runs inside the AppContainer. The parent supplies one JSON request."""
import json
import os
import sys
from pathlib import Path


def main() -> None:
    jail = Path(sys.argv[1])
    os.environ.clear()
    os.environ["SYSTEMROOT"] = r"C:\Windows"
    os.environ["WINDIR"] = r"C:\Windows"
    os.environ["PATH"] = r"C:\Windows\System32;C:\Windows"
    os.environ["TEMP"] = str(jail)
    os.environ["TMP"] = str(jail)
    os.environ["PYTHONUTF8"] = "1"
    request = json.loads((jail / "request.json").read_text(encoding="utf-8"))
    namespace = {}
    report = {"ok": False, "results": []}
    try:
        exec(request["source"], {"__builtins__": __builtins__}, namespace)
        function = namespace[request["name"]]
        for case in request["cases"]:
            try:
                actual = function(*case["args"])
                json.dumps(actual)
                report["results"].append({"actual": actual, "error": None})
            except Exception as exc:
                report["results"].append({
                    "actual": None,
                    "error": type(exc).__name__,
                    "winerror": getattr(exc, "winerror", None),
                })
        report["ok"] = True
    except Exception as exc:
        report["error"] = type(exc).__name__
        report["winerror"] = getattr(exc, "winerror", None)
    (jail / "result.json").write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    main()

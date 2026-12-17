"""Prepared HTTPS read-only agent probe. No automatic registration or retry.

Credential is provided only by the authorized host environment at activation.
No token or source text is logged. No listener or Git operation is available.
"""
import argparse
import hashlib
import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("REDIRECT_DENIED")


def probe(base_url, credential, expected_baseline, source_id):
    parsed = urllib.parse.urlsplit(base_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/") or parsed.port not in (None, 443)):
        raise ValueError("QUALIFIED_HTTPS_ORIGIN_REQUIRED")
    if not isinstance(credential, str) or not credential or "\n" in credential or "\r" in credential:
        raise ValueError("READER_CREDENTIAL_REQUIRED")
    if not re.fullmatch(r"[a-f0-9]{40}", expected_baseline) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", source_id):
        raise ValueError("EXACT_BASELINE_AND_SOURCE_ID_REQUIRED")
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def read(path):
        req = urllib.request.Request(base_url.rstrip("/") + path, headers={"Authorization": "Bearer " + credential})
        with opener.open(req, timeout=10) as response:
            data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("RESPONSE_TOO_LARGE")
        result = json.loads(data)
        if result.get("baseline_sha") != expected_baseline:
            raise ValueError("STALE_OR_DIFFERENT_BASELINE")
        return result
    context = read("/api/workforce/v1/context")
    source = read("/api/workforce/v1/sources/" + source_id + "?limit=256")
    return {"status": "READONLY_PROBE_COMPLETED", "provider_identity": "NOT_ATTESTED_BY_THIS_PROBE",
            "baseline_sha": expected_baseline, "service_id": context["service_id"],
            "tasks_visible": len(context["tasks"]), "source_sha256": source["sha256"],
            "page_sha256": hashlib.sha256(source["text"].encode()).hexdigest(),
            "writes_attempted": 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    parser.add_argument("--expected-baseline", required=True)
    parser.add_argument("--source", required=True)
    args = parser.parse_args()
    try:
        result = probe(args.origin, os.environ.get("NEXUS_WORKFORCE_READER"), args.expected_baseline, args.source)
    except Exception:
        print(json.dumps({"status": "BLOCKED", "reason": "READONLY_PROBE_FAILED"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

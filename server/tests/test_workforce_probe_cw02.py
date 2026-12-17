"""Prepared remote client: mock HTTPS transport only, never provider connectivity."""
import importlib.util
import json
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location("cw02_probe", Path(__file__).resolve().parents[2] / "tools/workforce_readonly_probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
BASE = "f9766517fa057893cc00a752e254e63815592bd1"


@pytest.mark.parametrize("origin", ["http://example.test", "https://example.test:8443", "https://user:password@example.test", "https://example.test/private", "https://example.test?token=x"])
def test_origin_must_be_https_qualified_origin(origin):
    with pytest.raises(ValueError): probe.probe(origin, "synthetic", BASE, "master")


def test_no_credential_forwarding_on_redirect():
    with pytest.raises(ValueError, match="REDIRECT_DENIED"):
        probe.NoRedirect().redirect_request(None, None, None, None, None, None)


def test_get_only_protocol_and_redacted_receipt(monkeypatch):
    calls = []
    class Response:
        def __init__(self, value): self.value = value
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, n): return json.dumps(self.value).encode()
    class Opener:
        def open(self, request, timeout):
            calls.append(request)
            if request.full_url.endswith("/context"):
                return Response({"baseline_sha": BASE, "service_id": "claude-cloud", "tasks": []})
            return Response({"baseline_sha": BASE, "sha256": "0" * 64, "text": "synthetic private page"})
    monkeypatch.setattr(probe.urllib.request, "build_opener", lambda *args: Opener())
    result = probe.probe("https://example.test", "synthetic-credential", BASE, "master")
    assert len(calls) == 2 and all(r.get_method() == "GET" for r in calls)
    assert result["writes_attempted"] == 0
    assert result["provider_identity"] == "NOT_ATTESTED_BY_THIS_PROBE"
    assert "synthetic-credential" not in json.dumps(result) and "synthetic private page" not in json.dumps(result)

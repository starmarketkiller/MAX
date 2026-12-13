"""The screen records only runs that happened."""
from __future__ import annotations

from jarvis_v1.openjarvis_screen import CAPABILITIES, FIXTURES, NEED_GB, STATES, run_screen


def test_fixtures_and_capabilities_stay_inside_the_declared_states():
    assert len(FIXTURES) == 9
    assert [item["id"] for item in FIXTURES] == list(range(1, 10))
    assert NEED_GB == 6.95
    names = [item["name"] for item in CAPABILITIES]
    assert "Global Intelligence" in names
    assert "Context Engine" in names
    for item in CAPABILITIES:
        assert item["state"] in STATES
    assert next(item for item in CAPABILITIES if item["name"] == "Global Intelligence")["state"] == "UNKNOWN"


def test_screen_does_not_invent_scores_below_the_memory_floor(tmp_path, monkeypatch):
    from jarvis_v1 import vault_context as vc, service_delegation as sd, principal_admission as pa
    from jarvis_v1.service_credential import ServiceCredential
    import time
    root = tmp_path / "checkout"
    main = tmp_path / "main"
    root.mkdir()
    (root / ".git").write_text("gitdir: " + str(main / ".git" / "worktrees" / "checkout"))
    d = main / "vault" / "04-System"
    d.mkdir(parents=True)
    for name, body in (
        ("PC-OPT-01.md", "PC-OPT-01"),
        ("Piano di Continuazione.md", "piano di continuazione per priorita"),
        ("Bake-Off.md", "qwen3 timeout squalificato bake-off"),
    ):
        (d / name).write_text("# " + body, encoding="utf-8")
    monkeypatch.setattr(vc, "ROOT", root)
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    owner = pa.admit_from_session("synthetic", lambda _: {
        "sub": pa.configured_owner_user(), "jti": "screen-test", "exp": time.time() + 600
    }, kinds=["vault"])
    store = sd.DelegationStore(tmp_path / "delegations.json")
    issued = sd.issue(store, owner, service_id="screen-test", kinds=["vault"], ttl_s=300)
    credential = ServiceCredential(store, issued.secret, kinds=["vault"])
    admitted = credential.admit()
    report = run_screen(6.58, principal=admitted)
    assert report["decision"] == "INSUFFICIENT_EVIDENCE"
    assert report["paired_runs"] == 0
    assert len(report["rows"]) == 18
    assert all(row["success"] is None for row in report["rows"] if row["status"] == "NOT_RUN")
    nexus = {row["id"]: row for row in report["rows"] if row["system"] == "nexus"}
    assert nexus[1]["status"] == "RUN" and nexus[1]["success"] is True
    assert nexus[1]["historical_index_used"] is False
    assert nexus[9]["status"] == "RUN" and nexus[9]["success"] is True
    assert nexus[9]["cycle_blocked"] is True
    assert nexus[9]["model_calls"] == 0
    assert nexus[2]["success"] is True
    assert "Piano di Continuazione" in nexus[2]["source"]
    assert nexus[3]["success"] is True
    assert "squalificato" in nexus[3]["excerpt"].lower()
    assert "Bake-Off" in nexus[3]["source"]
    for item_id in (4, 5, 6, 7, 8):
        assert nexus[item_id]["status"] == "NOT_RUN"
        assert "6.95" in nexus[item_id]["reason"]
    assert all(row["status"] == "NOT_RUN" for row in report["rows"] if row["system"] == "openjarvis")
    try:
        run_screen(6.58, openjarvis_runnable=True)
    except RuntimeError as exc:
        assert "not authorized" in str(exc)
    else:
        assert False

    sd.revoke(store, owner, issued.delegation_id)
    denied = run_screen(6.58, principal=admitted)
    assert all(r["status"] == "NOT_RUN" for r in denied["rows"] if r["system"] == "nexus" and r["id"] in (1, 2, 3))


def test_screen_unauthenticated_does_not_resolve_vault(monkeypatch):
    from jarvis_v1 import vault_context as vc
    def forbidden():
        raise AssertionError("unauthenticated vault resolution")
    monkeypatch.setattr(vc, "vault_resolution", forbidden)
    for principal in (None, "owner"):
        report = run_screen(6.58, principal=principal)
        rows = [r for r in report["rows"] if r["system"] == "nexus" and r["id"] in (1, 2, 3)]
        assert all(r["status"] == "NOT_RUN" and r["success"] is None for r in rows)

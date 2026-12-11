"""Round Q05 - causa dell'ordine-dipendenza di `test_multi_agent_workflow::test_unclaimed_coder_does_not_start`.

CAUSA (riprodotta): `mcp_read.read_via_mcp` scriveva `os.environ["NEXUS_CLAIM_TOKEN"]` nel processo e non lo toglieva. I sottoprocessi lanciati dopo (qui il
«coder senza claim») ereditavano un token e non terminavano con il codice 2 di «nessun claim». Il token di un claim e' un segreto: non deve vivere
nell'ambiente globale del processo (stessa famiglia di F-RL-34).
Questi test NON dipendono dall'ordine: provano direttamente l'invariante (l'ambiente del processo non cambia) e che il token arriva SOLO al figlio MCP."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis_v1 import mcp_read  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]


def test_q05_the_process_environment_is_not_changed_by_the_mcp_read(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_CLAIM_TOKEN", raising=False)
    seen = {}

    async def fake_session(root, allow, relative, *, body, claim_token=None):
        seen["claim_token"] = claim_token
        seen["env_during"] = os.environ.get("NEXUS_CLAIM_TOKEN")
        return {"tools": [], "payload": None, "error": None, "transport": "fake"}
    monkeypatch.setattr(mcp_read, "_session", fake_session)
    mcp_read.read_via_mcp(tmp_path, "a.txt", "a.txt", claim_token="SECRET-CLAIM-TOKEN")
    assert seen["claim_token"] == "SECRET-CLAIM-TOKEN"               # il token arriva alla sessione (figlio MCP) ...
    assert seen["env_during"] is None                                # ... non e' mai stato scritto nell'ambiente del processo ...
    assert "NEXUS_CLAIM_TOKEN" not in os.environ                     # ... e non resta dopo


def test_q05_an_existing_token_in_the_environment_is_left_exactly_as_it_was(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_CLAIM_TOKEN", "ALTRO-TOKEN")

    async def fake_session(root, allow, relative, *, body, claim_token=None):
        return {"tools": [], "payload": None, "error": None, "transport": "fake"}
    monkeypatch.setattr(mcp_read, "_session", fake_session)
    mcp_read.read_via_mcp(tmp_path, "a.txt", "a.txt", claim_token="TOKEN-DEL-CLAIM")
    assert os.environ["NEXUS_CLAIM_TOKEN"] == "ALTRO-TOKEN"


def test_q05_the_child_environment_carries_the_token_explicitly(tmp_path, monkeypatch):
    """Il figlio MCP riceve il token nel SUO ambiente (parametri del processo), cosi' l'autorizzazione del server MCP resta funzionante."""
    import asyncio
    captured = {}

    class Boom(Exception):
        pass

    def fake_params(**kw):
        captured.update(kw)
        raise Boom()
    monkeypatch.setattr(mcp_read, "StdioServerParameters", fake_params)
    with pytest.raises(Boom):
        asyncio.run(mcp_read._session(tmp_path, "a.txt", "a.txt", body=True, claim_token="TOK-FIGLIO"))
    assert captured["env"]["NEXUS_CLAIM_TOKEN"] == "TOK-FIGLIO"
    assert captured["env"]["NEXUS_MCP_ROOT"] == str(tmp_path)
    assert "NEXUS_CLAIM_TOKEN" not in os.environ


def test_q05_no_token_means_no_variable_in_the_child_environment(tmp_path, monkeypatch):
    import asyncio
    captured = {}

    class Boom(Exception):
        pass

    def fake_params(**kw):
        captured.update(kw)
        raise Boom()
    monkeypatch.setattr(mcp_read, "StdioServerParameters", fake_params)
    with pytest.raises(Boom):
        asyncio.run(mcp_read._session(tmp_path, "a.txt", "a.txt", body=True))
    assert "NEXUS_CLAIM_TOKEN" not in captured["env"]


def test_q05_an_empty_claim_is_refused_before_anything_is_started(tmp_path):
    with pytest.raises(PermissionError):
        mcp_read.read_via_mcp(tmp_path, "a.txt", "a.txt", claim_token="")


def test_q05_no_production_module_writes_the_claim_token_into_the_global_environment():
    """Regola statica: nessun modulo di produzione assegna NEXUS_CLAIM_TOKEN a os.environ (ammesso solo in un dizionario `env` passato a un figlio)."""
    import ast
    bad = []
    for p in list((SERVER / "jarvis_v1").glob("*.py")) + list((SERVER / "orchestrator_v1").rglob("*.py")):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            tgt = []
            if isinstance(n, ast.Assign):
                tgt = n.targets
            elif isinstance(n, ast.AugAssign):
                tgt = [n.target]
            for t in tgt:
                if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute) and t.value.attr == "environ" and isinstance(t.value.value, ast.Name)
                        and t.value.value.id == "os" and isinstance(t.slice, ast.Constant) and t.slice.value == "NEXUS_CLAIM_TOKEN"):
                    bad.append("%s:%d" % (p.name, n.lineno))
    assert not bad, "il token del claim e' scritto in os.environ: %s" % bad

"""Test dello strumento di recupero (sola lettura): id stabile con hash, versione, etichetta epistemica, oscuramento segreti, lookup del piano, nessuna scrittura nel Vault."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))
spec = importlib.util.spec_from_file_location("nexus_knowledge_query", ROOT / "tools" / "nexus_knowledge_query.py")
nkq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nkq)


def _vault(tmp_path):
    v = tmp_path / "vault"
    (v / "01-Trading").mkdir(parents=True)
    (v / "01-Trading" / "NEXUS - Diagonali corpo candela.md").write_text(
        "---\nepistemic: INDEX_NOT_VALIDATED\n---\n# Diagonali dal corpo della candela\nLe diagonali dal corpo candela hanno due ancore.\n"
        "api_key = abcdefghijklmnop1234\n", encoding="utf-8")
    return tmp_path


def test_query_returns_stable_id_version_and_redacts(tmp_path):
    root = _vault(tmp_path)
    out = nkq.query("diagonali corpo candela", root=str(root), principal=ADM)
    note = out["notes"][0]
    data = (root / "vault" / note["source"]).read_bytes()
    assert note["sha256"] == hashlib.sha256(data).hexdigest()
    assert note["id"] == "vault:%s@%s" % (note["source"], note["sha256"][:12])
    assert note["epistemic"] == "INDEX_NOT_VALIDATED" and note["modified"]
    assert "abcdefghijklmnop1234" not in json.dumps(out) and "RIGA OSCURATA" in note["snippet"]


def test_query_never_writes_to_the_vault(tmp_path):
    root = _vault(tmp_path)
    before = {p: p.read_bytes() for p in (root / "vault").rglob("*") if p.is_file()}
    nkq.query("diagonali", root=str(root), principal=ADM)
    after = {p: p.read_bytes() for p in (root / "vault").rglob("*") if p.is_file()}
    assert before == after


def test_plan_lookup_and_unknown_id():
    row = nkq.plan("bakeoff")
    assert row["status"] and row["source"]
    try:
        nkq.plan("non-existing-id")
    except KeyError:
        return
    raise AssertionError("KeyError attesa")


def _rel_vault(tmp_path):
    v = tmp_path / "vault"
    (v / "01-Trading").mkdir(parents=True)
    (v / "01-Trading" / "NEXUS - Fase BREAKOUT_ACC.md").write_text(
        "---\nepistemic: DERIVED_SUMMARY_NOT_VALIDATED\n---\n# Fase BREAKOUT_ACC\nStudio di BREAKOUT_ACC. Vedi [[NEXUS - Piano BREAKOUT_ACC]] e [[Nota inesistente]].\n", encoding="utf-8")
    (v / "01-Trading" / "NEXUS - Piano BREAKOUT_ACC.md").write_text("# Piano\nProssimo passo.\n", encoding="utf-8")
    (v / "01-Trading" / "Registers").mkdir()
    (v / "01-Trading" / "Registers" / "HYPOTHESIS_REGISTRY_EXTENDED.csv").write_text(
        "hypothesis,original_group,laws,original_text,validation_state,implementation_state,experiments_executed,continuation_plan\nH02,G,L01,Memoria geometrica,NON_VERIFICATA,NON_IMPLEMENTATA,NESSUNO,piano\n", encoding="utf-8-sig")
    return tmp_path


def test_related_links_strategy_registry_hypothesis_and_outgoing_notes(tmp_path):
    out = nkq.query("BREAKOUT_ACC fase H02", root=str(_rel_vault(tmp_path)), principal=ADM)
    rel = out["related"]
    assert any(s["strategy_id"] == "BREAKOUT_ACC" and "status" in s and "default_enabled" in s for s in rel["strategies"])
    assert [h["hypothesis"] for h in rel["hypotheses"]] == ["H02"] and rel["hypotheses"][0]["validation_state"] == "NON_VERIFICATA"
    assert [l["title"] for l in rel["links"]] == ["NEXUS - Piano BREAKOUT_ACC"]   # il link inesistente non e' inventato


def test_related_is_empty_without_matches_and_never_matches_substrings(tmp_path):
    out = nkq.query("diagonali", root=str(_vault(tmp_path)), principal=ADM)
    assert out["related"] == {"strategies": [], "hypotheses": [], "links": []}
    out2 = nkq.query("NOT_BREAKOUT_ACCX", root=str(_rel_vault(tmp_path / "b")), principal=ADM)
    assert out2["related"]["strategies"] == []


def test_query_does_not_leak_the_knowledge_root_into_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    nkq.query("diagonali", root=str(_vault(tmp_path)), principal=ADM)
    import os
    assert "NEXUS_KNOWLEDGE_ROOT" not in os.environ
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", "C:/previous/root")
    nkq.query("diagonali", root=str(_vault(tmp_path / "b")), principal=ADM)
    assert os.environ["NEXUS_KNOWLEDGE_ROOT"] == "C:/previous/root"

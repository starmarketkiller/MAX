"""Test dello strumento di recupero (sola lettura): id stabile con hash, versione, etichetta epistemica, oscuramento segreti, lookup del piano, nessuna scrittura nel Vault."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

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
    out = nkq.query("diagonali corpo candela", root=str(root))
    note = out["notes"][0]
    data = (root / "vault" / note["source"]).read_bytes()
    assert note["sha256"] == hashlib.sha256(data).hexdigest()
    assert note["id"] == "vault:%s@%s" % (note["source"], note["sha256"][:12])
    assert note["epistemic"] == "INDEX_NOT_VALIDATED" and note["modified"]
    assert "abcdefghijklmnop1234" not in json.dumps(out) and "RIGA OSCURATA" in note["snippet"]


def test_query_never_writes_to_the_vault(tmp_path):
    root = _vault(tmp_path)
    before = {p: p.read_bytes() for p in (root / "vault").rglob("*") if p.is_file()}
    nkq.query("diagonali", root=str(root))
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

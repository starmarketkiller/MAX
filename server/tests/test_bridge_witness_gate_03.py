"""Gate 03 / D1: receipt-chain witness with an owner-held pin. Proves what the pin adds - and, explicitly, what it does not."""
import shutil
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))

from jarvis_v1.bridge_admission import admit_checked, inventory  # noqa: E402
from jarvis_v1.bridge_credentials import ProtectedAnchor, ReceiptChainWitness  # noqa: E402
from jarvis_v1.bridge_witness import RECEIPT_RE  # noqa: E402
from test_bridge_credentials_gate_02 import FakeBackend, World  # noqa: E402

D = "d" * 64


def chain(tmp_path, n=3, **kw):
    w = ReceiptChainWitness(tmp_path / "witness.chain", **kw)
    for g in range(1, n + 1):
        w.record(g, "%064x" % g)
    return w


def test_the_chain_records_and_reports_the_latest(tmp_path):
    w = chain(tmp_path)
    assert w.latest() == (3, "%064x" % 3) and RECEIPT_RE.match(w.export_receipt())


def test_recording_must_follow_the_chain_and_is_idempotent(tmp_path):
    w = chain(tmp_path)
    w.record(3, "%064x" % 3)                                    # retry of the last record: no new line
    assert len((tmp_path / "witness.chain").read_text().splitlines()) == 3
    for bad in (5, 2, 0, True, "4"):
        with pytest.raises((PermissionError, ValueError)):
            w.record(bad, D)
    with pytest.raises(PermissionError):
        w.record(3, "%064x" % 99)                               # same generation, different digest


def test_tampering_with_one_receipt_is_detected(tmp_path):
    chain(tmp_path)
    p = tmp_path / "witness.chain"
    lines = p.read_text().splitlines()
    lines[1] = lines[1].replace("%064x" % 2, "%064x" % 7)
    p.write_text("\n".join(lines) + "\n")
    with pytest.raises(PermissionError, match="damaged"):
        ReceiptChainWitness(p).latest()


def test_without_a_pin_a_consistent_rollback_of_the_chain_is_NOT_detected(tmp_path):
    """The honest limit: truncating the chain consistently is invisible to a witness held in the same account."""
    w = chain(tmp_path, 4)
    p = tmp_path / "witness.chain"
    p.write_text("\n".join(p.read_text().splitlines()[:2]) + "\n")
    assert ReceiptChainWitness(p).latest()[0] == 2


def test_with_an_owner_held_pin_the_same_rollback_is_refused(tmp_path):
    w = chain(tmp_path, 4)
    pin = w.export_receipt()
    p = tmp_path / "witness.chain"
    p.write_text("\n".join(p.read_text().splitlines()[:2]) + "\n")
    with pytest.raises(PermissionError, match="older than the owner-held pin"):
        ReceiptChainWitness(p, pin=pin).latest()


def test_a_rewritten_history_diverges_from_the_pin(tmp_path):
    w = chain(tmp_path, 3)
    pin = w.export_receipt()
    forged = ReceiptChainWitness(tmp_path / "forged.chain")
    for g in range(1, 5):
        forged.record(g, "%064x" % (g + 100))                   # a perfectly consistent, LONGER, different history
    shutil.copy(tmp_path / "forged.chain", tmp_path / "witness.chain")
    with pytest.raises(PermissionError, match="diverges"):
        ReceiptChainWitness(tmp_path / "witness.chain", pin=pin).latest()


def test_a_chain_that_moved_forward_after_the_pin_is_accepted(tmp_path):
    w = chain(tmp_path, 3)
    pin = w.export_receipt()
    w.record(4, "%064x" % 4)
    assert ReceiptChainWitness(tmp_path / "witness.chain", pin=pin).latest()[0] == 4


@pytest.mark.parametrize("bad", ["", "NXW1:3", "NXW2:3:" + D, "NXW1:x:" + D, "NXW1:3:" + "Z" * 64, 3])
def test_a_malformed_pin_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        ReceiptChainWitness(tmp_path / "w.chain", pin=bad)


def test_a_signer_is_recorded_but_does_not_replace_the_pin(tmp_path):
    w = ReceiptChainWitness(tmp_path / "s.chain", signer=lambda b: b"\x01\x02")
    w.record(1, D)
    assert '"sig": "0102"' in (tmp_path / "s.chain").read_text()
    assert w.latest() == (1, D)


def test_the_chain_plugs_into_the_protected_anchor_and_catches_a_pin_regression(tmp_path):
    x = World(tmp_path).start()
    witness = ReceiptChainWitness(tmp_path / "ext" / "witness.chain")
    (tmp_path / "ext").mkdir()
    anchor = ProtectedAnchor(tmp_path / "anchor2" / "anchor.bin", x.root, FakeBackend(), witness)
    (tmp_path / "anchor2").mkdir()
    anchor.initialise(x.owner, inventory(x.root))
    assert anchor.expected() == inventory(x.root)
    pin = witness.export_receipt()
    anchor.recover(x.owner, inventory(x.root))                   # generation 2
    (tmp_path / "ext" / "witness.chain").write_text("")          # an attacker wipes the chain...
    witness.set_pin(pin)
    with pytest.raises(PermissionError):
        anchor.expected()                                        # ...and the owner-held pin makes the admission fail closed


def test_deleting_a_receipt_from_the_middle_breaks_the_link(tmp_path):
    """Gap found by mutation W03: each line is internally valid; only the prev-link exposes a removed neighbour."""
    chain(tmp_path, 4)
    p = tmp_path / "witness.chain"
    lines = p.read_text().splitlines()
    del lines[1]
    p.write_text("\n".join(lines) + "\n")
    with pytest.raises(PermissionError, match="damaged"):
        ReceiptChainWitness(p).latest()


def test_concurrent_writers_leave_one_consistent_chain(tmp_path):
    """Gap found by mutation W09: without the guard two processes append the same generation and fork the chain."""
    import subprocess
    import textwrap
    code = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        from jarvis_v1.bridge_credentials import ReceiptChainWitness
        w = ReceiptChainWitness(%r)
        for g in range(1, 41):
            try:
                w.record(g, "%%064x" %% g)
            except PermissionError:
                pass
    """) % (str(SERVER), str(tmp_path / "race.chain"))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(4)]
    assert [p.wait(timeout=120) for p in procs] == [0, 0, 0, 0]
    final = ReceiptChainWitness(tmp_path / "race.chain")
    assert final.latest() == (40, "%064x" % 40)
    assert len((tmp_path / "race.chain").read_text().splitlines()) == 40

def test_a_self_consistent_forged_middle_receipt_breaks_the_next_link(tmp_path):
    """Gap found by mutation W03: replacing receipt 2 by a correctly hashed forgery keeps every line valid and the numbering contiguous;
    only the link stored in receipt 3 exposes it."""
    import json
    from jarvis_v1.bridge_witness import _receipt_hash
    chain(tmp_path, 4)
    p = tmp_path / "witness.chain"
    lines = p.read_text().splitlines()
    first = json.loads(lines[0])
    forged = {"g": 2, "d": "e" * 64, "p": first["h"]}
    forged["h"] = _receipt_hash(2, forged["d"], forged["p"])
    lines[1] = json.dumps(forged, sort_keys=True)
    p.write_text("\n".join(lines) + "\n")
    with pytest.raises(PermissionError, match="damaged"):
        ReceiptChainWitness(p).latest()
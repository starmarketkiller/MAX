"""Gate 03 / Mission I: the VEGETA storage/consumption findings on the cache pilot, one test family each. 60/60 of the ported suite is NOT the evidence here."""
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.cache_pilot.local_batch_acceleration import run_batch  # noqa: E402
from jarvis_v1.cache_pilot.persistent_candidate_cache import PersistentCandidateCache, canonical, digest  # noqa: E402
from jarvis_v1.cache_pilot.single_flight import SingleFlight  # noqa: E402

KEY = b"k" * 32
OK = '{"a":1}'


def make(root, **kw):
    opts = dict(scope="synthetic", model_digest="a" * 64, verifier_digest="b" * 64, context_digest="c" * 64)
    opts.update(kw)
    return PersistentCandidateCache(root, **opts)


def forge(root, c, prompt, raw):
    """What an attacker with write access but WITHOUT the seal key can build."""
    key = c._key(prompt)
    stamp = c.clock()
    (Path(root) / (key + ".json")).write_bytes(canonical(dict(key=key, created=stamp, raw=raw, seal=digest([key, stamp, raw]))))


# ---- F-S1: unauthenticated seal ------------------------------------------------------------------------------------------------------
def test_without_a_key_the_seal_is_forgeable_and_the_cache_says_so(tmp_path):
    c = make(tmp_path)
    assert c.storage_authenticated is False
    forge(tmp_path, c, "p", '{"evil":true}')
    assert c.get("p") == '{"evil":true}'                      # the honest limit of the legacy seal


def test_with_a_key_a_forged_entry_is_refused(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    assert c.storage_authenticated is True
    assert c.put("p", OK) and c.get("p") == OK
    forge(tmp_path, c, "p", '{"evil":true}')                  # perfectly consistent, but sealed without the key
    assert c.get("p") is None


def test_a_different_key_cannot_read_the_entries(tmp_path):
    make(tmp_path, seal_key=KEY).put("p", OK)
    assert make(tmp_path, seal_key=b"z" * 32).get("p") is None


def test_a_tampered_payload_with_the_original_seal_is_refused(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    c.put("p", OK)
    f = next(tmp_path.glob("*.json"))
    record = json.loads(f.read_bytes())
    record["raw"] = '{"a":2}'
    f.write_bytes(canonical(record))
    assert c.get("p") is None


@pytest.mark.parametrize("bad", [b"short", "text", 12, bytearray(32)])
def test_a_malformed_seal_key_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        make(tmp_path, seal_key=bad)


# ---- F-G1: source and destination are part of the key --------------------------------------------------------------------------------
def test_source_and_destination_change_the_key_and_isolate_entries(tmp_path):
    a = make(tmp_path, seal_key=KEY, extra_binding=["src-1", "dst-1"])
    b = make(tmp_path, seal_key=KEY, extra_binding=["src-2", "dst-1"])
    c = make(tmp_path, seal_key=KEY, extra_binding=["src-1", "dst-2"])
    a.put("p", OK)
    assert a.get("p") == OK and b.get("p") is None and c.get("p") is None
    assert len({a._key("p"), b._key("p"), c._key("p")}) == 3


def test_without_extra_binding_the_key_is_the_legacy_one(tmp_path):
    assert make(tmp_path)._key("p") == make(tmp_path, extra_binding=[])._key("p")


@pytest.mark.parametrize("bad", [["a b"], [""], ["x" * 81], [1], ["a", "b", "c", "d", "e"]])
def test_an_invalid_extra_binding_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        make(tmp_path, extra_binding=bad)


# ---- F-S2: one handle, not path-then-read --------------------------------------------------------------------------------------------
def test_a_symlinked_entry_is_not_followed(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    c.put("p", OK)
    f = next(tmp_path.glob("*.json"))
    target = tmp_path / "elsewhere.bin"
    target.write_bytes(f.read_bytes())
    f.unlink()
    try:
        os.symlink(target, f)
    except (OSError, NotImplementedError):
        pytest.skip("BLOCKED_ENVIRONMENT: symlink privilege not available")
    assert c.get("p") is None


def test_identity_change_between_check_and_read_is_refused(tmp_path):
    """The handle opened is compared with the path inspected: simulate a swap by returning a different inode from fstat."""
    c = make(tmp_path, seal_key=KEY)
    c.put("p", OK)
    real_fstat = os.fstat

    def swapped(fd):
        r = real_fstat(fd)
        return os.stat_result((r.st_mode, r.st_ino + 1, r.st_dev, r.st_nlink, r.st_uid, r.st_gid, r.st_size, int(r.st_atime), int(r.st_mtime), int(r.st_ctime)))
    with patch("jarvis_v1.cache_pilot.persistent_candidate_cache.os.fstat", side_effect=swapped):
        assert c.get("p") is None
    assert c.get("p") == OK


def test_an_oversized_entry_is_refused_without_reading_it_all(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    c.put("p", OK)
    f = next(tmp_path.glob("*.json"))
    f.write_bytes(b"x" * 100001)
    assert c.get("p") is None


def test_a_directory_in_place_of_an_entry_is_refused(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    (tmp_path / (c._key("p") + ".json")).mkdir()
    assert c.get("p") is None


# ---- F-S3: publish first, evict after ------------------------------------------------------------------------------------------------
def test_a_failed_publication_keeps_every_previous_entry(tmp_path):
    c = make(tmp_path, seal_key=KEY, max_entries=2)
    c.put("a", OK)
    c.put("b", OK)
    with patch("jarvis_v1.cache_pilot.persistent_candidate_cache.os.replace", side_effect=OSError("boom")):
        assert c.put("c", OK) is False
    assert c.get("a") == OK and c.get("b") == OK              # nothing was evicted for an entry that never got published


def test_an_eviction_failure_does_not_fail_a_published_entry(tmp_path):
    c = make(tmp_path, seal_key=KEY, max_entries=1)
    c.put("a", OK)
    with patch.object(Path, "unlink", side_effect=OSError("locked")):
        assert c.put("b", OK) is True
    assert c.get("b") == OK


def test_capacity_is_still_enforced_after_publication(tmp_path):
    c = make(tmp_path, seal_key=KEY, max_entries=2)
    for i in range(5):
        assert c.put(str(i), OK)
    assert len(list(tmp_path.glob("*.json"))) == 2 and c.get("4") == OK


# ---- F-R1: revocation between the last admission and publication --------------------------------------------------------------------
class Worker:
    def __init__(self):
        self.calls = 0

    def call_local_model(self, prompt, **kw):
        self.calls += 1
        return {"success": True, "response_text": OK}


def admit_sequence(values):
    it = iter(values)
    last = [True]

    def admit(_id=None):
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]
    return admit


def test_a_grant_lost_right_after_publication_takes_the_entry_back(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    # admit is called many times per job; make it fail exactly on the call that follows the publication
    state = {"published": False}
    real_put = c.put

    def put(prompt, raw):
        r = real_put(prompt, raw)
        state["published"] = True
        return r
    c.put = put
    admit = lambda _id=None: not state["published"]            # noqa: E731  (revoked as soon as the entry exists)
    out = run_batch(Worker(), [{"id": "j", "prompt": "synthetic"}], admit, lambda i, v: True, persistent_cache=c)
    assert out[0]["status"] == "BLOCKED"
    assert c.get("synthetic") is None                          # compensated: nothing stays published for a revoked grant


def test_the_guard_wraps_the_final_admission_and_the_publication(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    events = []

    @contextmanager
    def guard():
        events.append("enter")
        yield
        events.append("exit")
    real_put = c.put
    c.put = lambda p, r: (events.append("put"), real_put(p, r))[1]
    run_batch(Worker(), [{"id": "j", "prompt": "synthetic"}], lambda i=None: True, lambda i, v: True, persistent_cache=c, guard=guard)
    assert events == ["enter", "put", "exit"]


def test_a_revocation_taking_the_guard_first_blocks_the_publication(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    revoked = {"v": False}

    @contextmanager
    def guard():
        revoked["v"] = True                                    # the revoker won the lock: by the time we hold it the grant is gone
        yield
    puts = []
    real_put = c.put
    c.put = lambda p, r: (puts.append(p), real_put(p, r))[1]
    out = run_batch(Worker(), [{"id": "j", "prompt": "synthetic"}], lambda i=None: not revoked["v"], lambda i, v: True, persistent_cache=c, guard=guard)
    assert out[0]["status"] == "BLOCKED" and c.get("synthetic") is None
    assert puts == []                                          # not published-then-compensated: never published at all


def test_single_flight_compensates_when_the_grant_is_lost_after_publication(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    flight = SingleFlight(c, grant_scope="c" * 64, timeout=5)
    state = {"n": 0}

    def admit():
        state["n"] += 1
        return not (c.get("p") is not None)                    # revoked as soon as the entry is visible
    status, raw = flight.execute("p", admit=admit, validate=lambda x: x == OK, produce=lambda: OK)
    assert status == "BLOCKED" and raw is None and c.get("p") is None


def test_single_flight_without_revocation_still_publishes_and_reuses(tmp_path):
    c = make(tmp_path, seal_key=KEY)
    flight = SingleFlight(c, grant_scope="c" * 64, timeout=5)
    produce = Mock(return_value=OK)
    assert flight.execute("p", admit=lambda: True, validate=lambda x: x == OK, produce=produce) == ("PRODUCED", OK)
    assert flight.execute("p", admit=lambda: True, validate=lambda x: x == OK, produce=produce) == ("REUSED", OK)
    assert produce.call_count == 1

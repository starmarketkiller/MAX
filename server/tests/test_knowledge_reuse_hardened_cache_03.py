"""Gate 03 / Mission J: the reuse chain over the HARDENED cache. Every original reviewed-reuse test is re-run against a keyed, source-bound cache
(inherited), plus the cases the unkeyed cache could not refuse: a content-identical but forged entry, and an entry of another source."""
import os
import sys
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_knowledge_reuse_reviewed_reuse_03 as prior  # noqa: E402
from jarvis_v1.cache_pilot.authenticated_candidate_cache import AuthenticatedCandidateCache  # noqa: E402
from jarvis_v1.cache_pilot.persistent_candidate_cache import canonical, digest  # noqa: E402
from jarvis_v1.knowledge_reuse.bound_knowledge import assess_all  # noqa: E402

KEY = b"j" * 32


def keyed(root, principal, **kw):
    return AuthenticatedCandidateCache(root, principal=principal, model_digest="a" * 64, verifier_digest="b" * 64, context_digest="c" * 64,
                                       seal_key=KEY, **kw)


class KeyedWorld(prior.Tests):
    """All the original reviewed-reuse tests, now against a keyed cache bound to the source and the destination."""

    def setUp(self):
        super().setUp()
        self.cache = keyed(self.root / "cache-keyed", self.owner, source_id=self.src, destination="cache-destination")
        self.assertTrue(self.cache.storage_authenticated)
        self.assertTrue(self.cache.put("p", self.raw))

    def test_a_content_identical_but_forged_entry_is_refused(self):
        inner = self.cache._cache
        key = inner._key("p")
        f = Path(inner.root) / (key + ".json")
        stamp = inner.clock()
        f.write_bytes(canonical(dict(key=key, created=stamp, raw=self.raw, seal=digest([key, stamp, self.raw]))))   # same content, no key
        self.assertEqual(self.read(), None)                                                                        # provenance, not content, decides

    def test_an_entry_of_another_source_is_not_reused(self):
        other = keyed(self.root / "cache-keyed", self.owner, source_id="TASK_OTHER_SOURCE", destination="cache-destination")
        self.assertIsNone(other.get("p"))
        self.assertEqual(self.read(), self.raw)

    def test_an_entry_for_another_destination_is_not_reused(self):
        other = keyed(self.root / "cache-keyed", self.owner, source_id=self.src, destination="cache-other")
        self.assertIsNone(other.get("p"))


class TestAssessAll:
    """Refusal of obsolete / invalidated / contradictory knowledge is decided BEFORE anything is read."""

    def claim(self, **kw):
        base = dict(claim_id="c1", evidence_status="supported", evidence_strength="strong", evidence_links=["l"])
        base.update(kw)
        return base

    def test_invalidated_conflicting_and_invalid_are_blocked_even_when_others_are_missing(self):
        required = {"c1": "x", "c2": "y"}
        for bad in (dict(evidence_status="invalidated"), dict(evidence_status="conflicting"), dict(evidence_strength="invalid")):
            assert assess_all([self.claim(**bad)], required) == "BLOCKED"

    def test_missing_or_changed_claims_need_revalidation_not_reuse(self):
        assert assess_all([], {"c1": "x"}) == "REVALIDATE"
        assert assess_all([self.claim()], {"c1": "not-the-fingerprint"}) == "REVALIDATE"

    def test_an_empty_or_malformed_requirement_never_authorises_reuse(self):
        for required in ({}, None, [], "c1"):
            assert assess_all([self.claim()], required) == "REVALIDATE"

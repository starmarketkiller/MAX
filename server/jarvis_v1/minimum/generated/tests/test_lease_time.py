import unittest
from jarvis_v1.minimum.generated.lease_time import lease_seconds_left as l
class T(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(l("2026-12-21T00:15:00Z", "2026-12-21T00:00:00Z"), 900)
    def test_offsets(self):
        self.assertEqual(l("2026-12-21T01:15:00+01:00", "2026-12-21T00:14:00Z"), 60)
    def test_fraction_floor(self):
        self.assertEqual(l("2026-12-21T00:00:10.900Z", "2026-12-21T00:00:00Z"), 10)
    def test_expired(self):
        self.assertEqual(l("2026-12-21T00:00:00Z", "2026-12-21T00:00:01Z"), 0)
    def test_errors(self):
        with self.assertRaises(ValueError):
            l("2026-12-21T00:00:00", "2026-12-21T00:00:00Z")
        with self.assertRaises(ValueError):
            l("domani", "2026-12-21T00:00:00Z")
        with self.assertRaises(TypeError):
            l(1, "2026-12-21T00:00:00Z")

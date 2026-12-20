import math, unittest
from jarvis_v1.minimum.generated.fmt_duration import fmt_duration
class T(unittest.TestCase):
    def test_examples(self):
        for v, e in [(0, "0 s"), (59.4, "59 s"), (61, "1 min 1 s"), (120, "2 min"), (3600, "1 h"), (3725, "1 h 2 min"), (90061, "1 g 1 h"), (86400, "1 g"), (59.6, "1 min")]:
            self.assertEqual(fmt_duration(v), e, v)
    def test_invalid(self):
        for v in (None, -5, "abc", float("nan"), True):
            self.assertEqual(fmt_duration(v), "\u2014", v)
    def test_two_units_only(self):
        self.assertEqual(fmt_duration(90061 + 61), "1 g 1 h")
        self.assertEqual(fmt_duration(3661), "1 h 1 min")

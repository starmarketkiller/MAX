import unittest
from jarvis_v1.minimum.generated.inference_summary import summarize_usage as s
class T(unittest.TestCase):
    def test_basic(self):
        recs = [{"model": "a", "success": True, "wall_s": 2, "premium": False},
                {"model": "a", "success": False, "wall_s": 1.5, "premium": False},
                {"model": "b", "success": True, "cached": True, "wall_s": 0, "premium": False}]
        self.assertEqual(s(recs), {"models": {"a": {"calls": 2, "ok": 1, "cached": 0, "seconds": 3.5},
                                              "b": {"calls": 1, "ok": 1, "cached": 1, "seconds": 0.0}}, "total_calls": 3, "premium": 0})
    def test_premium_default(self):
        self.assertEqual(s([{"model": "x"}])["premium"], 1)
    def test_skip_invalid(self):
        self.assertEqual(s([None, {"model": ""}, {"success": True}, {"model": "m", "wall_s": True, "premium": False}]),
                         {"models": {"m": {"calls": 1, "ok": 0, "cached": 0, "seconds": 0.0}}, "total_calls": 1, "premium": 0})
    def test_empty(self):
        self.assertEqual(s([]), {"models": {}, "total_calls": 0, "premium": 0})
    def test_type(self):
        with self.assertRaises(TypeError):
            s({"model": "a"})

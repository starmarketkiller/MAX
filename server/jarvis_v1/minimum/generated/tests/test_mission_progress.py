import unittest
from jarvis_v1.minimum.generated.mission_progress import mission_progress as m
class T(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(m([{"status": "DONE"}, {"status": "RUNNING"}]), {"total": 2, "done": 1, "failed": 0, "percent": 50})
        self.assertEqual(m([]), {"total": 0, "done": 0, "failed": 0, "percent": 0})
        self.assertEqual(m([{"status": "DONE"}] * 2 + [{"status": "FAILED"}]), {"total": 3, "done": 2, "failed": 1, "percent": 67})
    def test_odd_items(self):
        self.assertEqual(m([{"status": "done"}, 5, {}, {"status": "DONE"}]), {"total": 4, "done": 1, "failed": 0, "percent": 25})
    def test_type(self):
        with self.assertRaises(TypeError):
            m(None)
        with self.assertRaises(TypeError):
            m("DONE")

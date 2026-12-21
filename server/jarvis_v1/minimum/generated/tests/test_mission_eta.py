import unittest
from jarvis_v1.minimum.generated.mission_eta import eta_seconds as e
class T(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(e(120, 2, 5), 180)
        self.assertEqual(e(10.0, 3, 4), 3)
    def test_edges(self):
        self.assertEqual(e(50, 4, 4), 0)
        self.assertEqual(e(0, 0, 0), 0)
        self.assertIsNone(e(30, 0, 3))
    def test_value_errors(self):
        for args in [(-1, 1, 2), (1, 3, 2), (1, -1, 2), (float("nan"), 1, 2)]:
            with self.assertRaises(ValueError):
                e(*args)
    def test_type_errors(self):
        for args in [("1", 1, 2), (1, 1.0, 2), (1, True, 2), (True, 1, 2)]:
            with self.assertRaises(TypeError):
                e(*args)

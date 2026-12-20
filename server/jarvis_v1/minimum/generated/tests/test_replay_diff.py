import unittest
from jarvis_v1.minimum.generated.replay_diff import first_divergence as f
class T(unittest.TestCase):
    def test_equal_key_order(self):
        self.assertEqual(f([{"a": 1, "b": [1, 2]}], [{"b": [1, 2], "a": 1}]), -1)
    def test_first_difference(self):
        self.assertEqual(f([1, 2, 3, 4], [1, 2, 9, 4]), 2)
    def test_prefix(self):
        self.assertEqual(f([1, 2], [1, 2, 3]), 2)
        self.assertEqual(f([], [0]), 0)
    def test_int_vs_float(self):
        self.assertEqual(f([1], [1.0]), 0)
    def test_errors(self):
        with self.assertRaises(TypeError):
            f((1,), [1])
        with self.assertRaises(ValueError):
            f([float("nan")], [1])

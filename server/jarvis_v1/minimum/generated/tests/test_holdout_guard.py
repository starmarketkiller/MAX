import unittest
from jarvis_v1.minimum.generated.holdout_guard import sealed_window as w
class T(unittest.TestCase):
    def test_inside(self):
        self.assertEqual(w("2024-12-25"), "development_internal_validation")
        self.assertEqual(w("2025-10-01"), "locked_validation")
        self.assertEqual(w("2026-05-05"), "final_holdout")
    def test_bounds(self):
        self.assertEqual(w("2024-08-04"), "development_internal_validation")
        self.assertEqual(w("2026-09-16"), "final_holdout")
        self.assertIsNone(w("2024-08-03"))
    def test_outside(self):
        self.assertIsNone(w("2023-01-01"))
        self.assertIsNone(w("2026-12-20"))
    def test_invalid(self):
        for bad in ["2025-13-01", "2025/01/01", "20250101", "2025-1-01"]:
            with self.assertRaises(ValueError):
                w(bad)
    def test_type(self):
        with self.assertRaises(TypeError):
            w(20250101)

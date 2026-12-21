import unittest
from jarvis_v1.minimum.generated.ollama_ps import resident_models as r
G = 1024 ** 3
class T(unittest.TestCase):
    def test_basic_sorted(self):
        p = {"models": [{"name": "qwen", "size": 3 * G}, {"name": "gemma", "size": 5 * G, "size_vram": G // 2}]}
        self.assertEqual(r(p), [{"name": "gemma", "size_gb": 5.0, "vram_gb": 0.5}, {"name": "qwen", "size_gb": 3.0, "vram_gb": 0.0}])
    def test_tie_by_name(self):
        p = {"models": [{"name": "b", "size": G}, {"name": "a", "size": G}]}
        self.assertEqual([m["name"] for m in r(p)], ["a", "b"])
    def test_invalid_entries_skipped(self):
        p = {"models": [None, {"name": "", "size": 1}, {"name": "x", "size": -1}, {"name": "y", "size": True}, {"name": "z", "size": 0}]}
        self.assertEqual(r(p), [{"name": "z", "size_gb": 0.0, "vram_gb": 0.0}])
    def test_no_models(self):
        self.assertEqual(r({}), [])
        self.assertEqual(r({"models": "x"}), [])
    def test_type(self):
        with self.assertRaises(TypeError):
            r([])

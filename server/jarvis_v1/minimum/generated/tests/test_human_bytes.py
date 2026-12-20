import unittest
from jarvis_v1.minimum.generated.human_bytes import human_bytes as h
class T(unittest.TestCase):
    def test_examples(self):
        for v, e in [(0, "0 B"), (1023, "1023 B"), (1024, "1 KB"), (1536, "1,5 KB"), (1048576, "1 MB"), (21318225920, "19,9 GB"), (5 * 1024 ** 5, "5120 TB")]:
            self.assertEqual(h(v), e, v)
    def test_errors(self):
        with self.assertRaises(ValueError):
            h(-1)
        for v in (None, "1", True):
            with self.assertRaises(TypeError):
                h(v)

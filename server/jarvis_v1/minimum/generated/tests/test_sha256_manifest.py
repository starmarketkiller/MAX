import unittest
from jarvis_v1.minimum.generated.sha256_manifest import parse_sha256_manifest as p
H = "0123456789abcdef" * 4
class T(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(p(H + "  a.txt\n" + H.upper() + " *b/c.bin\n"), {"a.txt": H, "b/c.bin": H})
    def test_comments_blank_crlf(self):
        self.assertEqual(p("# header\r\n\r\n" + H + "  x y.json\r\n"), {"x y.json": H})
    def test_malformed(self):
        for bad in ["zz  a", H[:-1] + "  a", H + "a", H]:
            with self.assertRaises(ValueError):
                p(bad)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            p(H + "  a\n" + H + "  a\n")
    def test_type(self):
        with self.assertRaises(TypeError):
            p(b"x")

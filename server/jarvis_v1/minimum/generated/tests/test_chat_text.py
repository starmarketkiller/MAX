import unittest
from jarvis_v1.minimum.generated.chat_text import clean_chat_text as c
class T(unittest.TestCase):
    def test_examples(self):
        self.assertEqual(c("  ciao\r\nJarvis\x07  "), "ciao\nJarvis")
        self.assertEqual(c("a\n\n\n\nb"), "a\n\nb")
        self.assertEqual(c("a\rb"), "a\nb")
        self.assertEqual(c("tab\tok\x00"), "tab\tok")
    def test_truncate(self):
        self.assertEqual(c("x" * 50, max_len=10), "x" * 10)
        self.assertEqual(len(c("y" * 5000)), 2000)
    def test_type(self):
        with self.assertRaises(TypeError):
            c(5)
    def test_unicode_kept(self):
        self.assertEqual(c("perché è così"), "perché è così")

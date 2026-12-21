import unittest
from jarvis_v1.minimum.generated.chat_split import split_message as s
class T(unittest.TestCase):
    def test_short(self):
        self.assertEqual(s("  ciao  ", 10), ["ciao"])
    def test_words(self):
        self.assertEqual(s("alfa beta gamma delta", 10), ["alfa beta", "gamma", "delta"])
    def test_hard_cut(self):
        self.assertEqual(s("abcdefghij", 4), ["abcd", "efgh", "ij"])
    def test_empty(self):
        self.assertEqual(s(" \n ", 5), [])
    def test_errors(self):
        with self.assertRaises(TypeError):
            s(None, 5)
        for bad in (0, True, 2.0):
            with self.assertRaises(ValueError):
                s("x", bad)

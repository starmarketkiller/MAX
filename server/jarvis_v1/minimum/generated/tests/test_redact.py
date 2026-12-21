import unittest
from jarvis_v1.minimum.generated.redact import redact_secrets as r
class T(unittest.TestCase):
    def test_key_value(self):
        self.assertEqual(r("token=abc123 resto"), "token=[REDACTED] resto")
        self.assertEqual(r("API_KEY: sk-1"), "API_KEY: [REDACTED]")
    def test_bearer(self):
        self.assertEqual(r("Authorization: Bearer eyJ.x.y"), "Authorization: Bearer [REDACTED]")
    def test_tailscale(self):
        self.assertEqual(r("chiave tskey-auth-k123-ABC fine"), "chiave [REDACTED] fine")
    def test_hex(self):
        self.assertEqual(r("sha " + "a" * 64 + "."), "sha [REDACTED].")
        self.assertEqual(r("id " + "a" * 31), "id " + "a" * 31)
    def test_untouched_and_type(self):
        self.assertEqual(r("tokenizer pronto, password non impostata"), "tokenizer pronto, password non impostata")
        with self.assertRaises(TypeError):
            r(None)

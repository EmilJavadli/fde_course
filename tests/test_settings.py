import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from mje_patterns.config import Settings

STRONG = "k" * 40
PROD_DB = "postgresql://user:pw@db.example.com:5432/mje"   # fake; nothing connects to it
BASE_ENV = {"MJE_API_KEYS": "dev-key", "MJE_WEBHOOK_SECRET": "wh-secret"}
PROD_BLOB = "DefaultEndpointsProtocol=https;AccountName=fake;AccountKey=ZmFrZQ==;EndpointSuffix=core.windows.net"

def make(env: dict) -> Settings:
    """Build Settings from exactly these env vars, ignoring any real .env file."""
    with patch.dict(os.environ, env, clear=True):
        return Settings(_env_file=None)


class TestTask1RequiredSecrets(unittest.TestCase):
    def test_missing_api_keys_fails_at_startup(self):
        with self.assertRaises(ValidationError) as ctx:
            make({"MJE_WEBHOOK_SECRET": "x"})
        self.assertIn("api_keys", str(ctx.exception))

    def test_missing_webhook_secret_fails_at_startup(self):
        with self.assertRaises(ValidationError):
            make({"MJE_API_KEYS": "dev-key"})

    def test_reads_values_with_prefix(self):
        s = make({**BASE_ENV, "MJE_LOG_LEVEL": "DEBUG", "MJE_REQUEST_TIMEOUT_S": "5"})
        self.assertEqual(s.log_level, "DEBUG")
        self.assertEqual(s.request_timeout_s, 5.0)

    def test_defaults_used_when_not_set(self):
        s = make(BASE_ENV)
        self.assertEqual(s.app_env, "dev")
        self.assertEqual(s.data_dir, Path("data"))

    def test_prod_accepts_strong_secrets(self):
        s = make({"MJE_APP_ENV": "prod", "MJE_API_KEYS": STRONG,
                    "MJE_WEBHOOK_SECRET": STRONG, "MJE_DATABASE_URL": PROD_DB,
                      "MJE_INTAKE_BACKEND": "blob", "MJE_BLOB_CONNECTION_STRING": PROD_BLOB})
        self.assertEqual(s.app_env, "prod")

    def test_prod_rejects_sqlite(self):
        with self.assertRaisesRegex(ValidationError, "real database"):
            make({"MJE_APP_ENV": "prod", "MJE_API_KEYS": STRONG, "MJE_WEBHOOK_SECRET": STRONG})


class TestTask2SecretsStayHidden(unittest.TestCase):
    def test_repr_does_not_show_secrets(self):
        s = make({"MJE_API_KEYS": "super-secret-123", "MJE_WEBHOOK_SECRET": "wh-very-secret"})
        text = repr(s) + str(s) + str(s.model_dump())
        self.assertNotIn("super-secret-123", text)
        self.assertNotIn("wh-very-secret", text)

    def test_safe_summary_masks_secrets(self):
        s = make({"MJE_API_KEYS": "a-key,b-key", "MJE_WEBHOOK_SECRET": "wh"})
        summary = str(s.safe_summary())
        self.assertNotIn("a-key", summary)
        self.assertIn("2 key(s) configured", summary)


class TestTask3Validation(unittest.TestCase):
    def test_invalid_log_level_rejected(self):
        with self.assertRaises(ValidationError):
            make({**BASE_ENV, "MJE_LOG_LEVEL": "LOUD"})

    def test_timeout_must_be_positive_and_bounded(self):
        for bad in ["0", "-1", "999"]:
            with self.subTest(timeout=bad), self.assertRaises(ValidationError):
                make({**BASE_ENV, "MJE_REQUEST_TIMEOUT_S": bad})

    def test_prod_rejects_weak_api_key(self):
        with self.assertRaises(ValidationError):
            make({"MJE_APP_ENV": "prod", "MJE_API_KEYS": "dev-key", "MJE_WEBHOOK_SECRET": STRONG})

    def test_prod_rejects_short_webhook_secret(self):
        with self.assertRaises(ValidationError):
            make({"MJE_APP_ENV": "prod", "MJE_API_KEYS": STRONG, "MJE_WEBHOOK_SECRET": "short"})



class TestTask4KeyRotation(unittest.TestCase):
    def test_old_and_new_keys_both_accepted(self):
        s = make({**BASE_ENV, "MJE_API_KEYS": "new-key, old-key"})
        self.assertTrue(s.is_valid_api_key("new-key"))
        self.assertTrue(s.is_valid_api_key("old-key"))
        self.assertFalse(s.is_valid_api_key("wrong"))

    def test_stray_comma_is_rejected(self):
        with self.assertRaises(ValidationError):
            make({**BASE_ENV, "MJE_API_KEYS": "new-key,,old-key"})


class TestTask5Precedence(unittest.TestCase):
    def test_env_var_beats_dotenv_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("MJE_LOG_LEVEL=WARNING\nMJE_API_KEYS=dev-key\nMJE_WEBHOOK_SECRET=x\n")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(Settings(_env_file=env_file).log_level, "WARNING")
            with patch.dict(os.environ, {"MJE_LOG_LEVEL": "ERROR"}, clear=True):
                self.assertEqual(Settings(_env_file=env_file).log_level, "ERROR")


if __name__ == "__main__":
    unittest.main()
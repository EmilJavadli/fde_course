"""Settings rules for the file intake."""
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from mje_patterns.config import Settings

STRONG = "k" * 40
PROD_DB = "postgresql://user:pw@db.example.com:5432/mje"
PROD_BLOB = "DefaultEndpointsProtocol=https;AccountName=fake;AccountKey=ZmFrZQ==;EndpointSuffix=core.windows.net"
PROD_ENV = {"MJE_APP_ENV": "prod", "MJE_API_KEYS": STRONG, "MJE_WEBHOOK_SECRET": STRONG,
            "MJE_DATABASE_URL": PROD_DB, "MJE_INTAKE_BACKEND": "blob",
            "MJE_BLOB_CONNECTION_STRING": PROD_BLOB}
DEV_ENV = {"MJE_API_KEYS": "k", "MJE_WEBHOOK_SECRET": "w"}


def make(env: dict) -> Settings:
    with patch.dict(os.environ, env, clear=True):
        return Settings(_env_file=None)


class TestIntakeSettings(unittest.TestCase):
    def test_local_is_the_default(self):
        self.assertEqual(make(DEV_ENV).intake_backend, "local")

    def test_blob_needs_a_connection_string(self):
        with self.assertRaisesRegex(ValidationError, "BLOB_CONNECTION_STRING"):
            make({**DEV_ENV, "MJE_INTAKE_BACKEND": "blob"})

    def test_prod_accepts_full_cloud_setup(self):
        self.assertEqual(make(PROD_ENV).intake_backend, "blob")

    def test_prod_rejects_local_folders(self):
        with self.assertRaisesRegex(ValidationError, "blob storage"):
            make({**PROD_ENV, "MJE_INTAKE_BACKEND": "local"})

    def test_invalid_container_name_rejected(self):
        with self.assertRaises(ValidationError):
            make({**DEV_ENV, "MJE_BLOB_CONTAINER": "My_Container"})

    def test_connection_string_is_hidden(self):
        s = make(PROD_ENV)
        text = repr(s) + str(s.model_dump()) + str(s.safe_summary())
        self.assertNotIn("AccountKey", text)


if __name__ == "__main__":
    unittest.main()
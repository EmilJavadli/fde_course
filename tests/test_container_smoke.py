import os
import unittest

import httpx

BASE_URL = os.environ.get("SMOKE_BASE_URL")


@unittest.skipUnless(BASE_URL, "set SMOKE_BASE_URL to run container smoke tests")
class TestContainerSmoke(unittest.TestCase):
    def setUp(self):
        self.client = httpx.Client(base_url=BASE_URL, timeout=5.0)

    def tearDown(self):
        self.client.close()

    def test_health_returns_200(self):
        response = self.client.get("/health")  # change if your path differs
        self.assertEqual(response.status_code, 200)

    def test_protected_endpoint_needs_api_key(self):
        response = self.client.post("/v1/analyses", json={})
        self.assertEqual(response.status_code, 401)

    def test_docs_are_served(self):
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("paths", response.json())


if __name__ == "__main__":
    unittest.main()
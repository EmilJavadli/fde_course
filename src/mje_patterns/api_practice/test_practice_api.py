import unittest

from fastapi.testclient import TestClient

import practice_api

INVOICE = {"vendor": "ACME Sp. z o.o.", "amount": "1230.50", "currency": "PLN",
           "due_date": "2027-01-31"}


class TestParameters(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(practice_api.app)

    def test_task1_hello_with_name(self):
        response = self.client.get("/hello/Emil")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"message": "Hello, Emil!"})

    def test_task2_double_converts_path_to_int(self):
        self.assertEqual(self.client.get("/double/21").json(), {"result": 42})
        self.assertEqual(self.client.get("/double/abc").status_code, 422)

    def test_task3_convert_with_query_parameters(self):
        self.assertEqual(self.client.get("/convert?amount=100&rate=0.25").json(),
                         {"result": "25.00"})
        self.assertEqual(self.client.get("/convert?amount=100").json(), {"result": "100.00"})
        self.assertEqual(self.client.get("/convert?rate=2").status_code, 422)      # amount missing
        self.assertEqual(self.client.get("/convert?amount=1&rate=0").status_code, 422)


class TestInvoices(unittest.TestCase):
    def setUp(self):
        practice_api._INVOICES.clear()
        self.addCleanup(practice_api._INVOICES.clear)
        self.client = TestClient(practice_api.app)

    def create(self, **changes):
        return self.client.post("/invoices", json={**INVOICE, **changes})

    def test_task4_create_returns_201_with_id_and_open_status(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertIsInstance(body["id"], int)
        self.assertEqual(body["status"], "open")
        self.assertEqual(body["amount"], "1230.50")

    def test_task4_invalid_body_returns_422(self):
        for field, value in [("amount", "-5"), ("currency", "GBP"), ("vendor", "")]:
            with self.subTest(field=field):
                self.assertEqual(self.create(**{field: value}).status_code, 422)

    def test_task5_get_existing_and_missing(self):
        invoice_id = self.create().json()["id"]
        self.assertEqual(self.client.get(f"/invoices/{invoice_id}").status_code, 200)

        missing = self.client.get("/invoices/999")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json(), {"detail": "Invoice 999 not found"})

    def test_task6_filter_by_currency_and_limit(self):
        self.create(currency="PLN")
        self.create(currency="EUR")
        self.create(currency="PLN")

        pln = self.client.get("/invoices?currency=PLN").json()
        self.assertEqual(len(pln), 2)
        self.assertEqual(len(self.client.get("/invoices?limit=1").json()), 1)
        self.assertEqual(self.client.get("/invoices?currency=GBP").status_code, 422)

    def test_task7_pay_once_then_conflict(self):
        invoice_id = self.create().json()["id"]

        first = self.client.post(f"/invoices/{invoice_id}/pay")
        second = self.client.post(f"/invoices/{invoice_id}/pay")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["status"], "paid")
        self.assertEqual(second.status_code, 409)

    def test_task8_internal_field_is_never_returned(self):
        invoice_id = self.create().json()["id"]
        for response in [self.client.get(f"/invoices/{invoice_id}"),
                         self.client.get("/invoices")]:
            self.assertNotIn("approver_email", response.text)

    def test_task9_delete_returns_204_then_404(self):
        invoice_id = self.create().json()["id"]

        deleted = self.client.delete(f"/invoices/{invoice_id}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(deleted.content, b"")
        self.assertEqual(self.client.delete(f"/invoices/{invoice_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/invoices/{invoice_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
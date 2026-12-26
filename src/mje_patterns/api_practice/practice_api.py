from fastapi import FastAPI
from fastapi.testclient import TestClient

"""Practice API: fill in the TODOs."""
from datetime import date
from decimal import Decimal
from itertools import count
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field

app = FastAPI(title="Invoice Practice API")

# ---------- Tasks 1–3: path and query parameters ----------
# TODO Task 1: GET /hello/{name} → {"message": "Hello, <name>!"}
# TODO Task 2: GET /double/{n}   → {"result": n * 2}; n must be an int
# TODO Task 3: GET /convert?amount=...&rate=... → {"result": amount * rate rounded to 2}
#              amount required (Decimal); rate optional, default 1, must be > 0

@app.get("/hello/{name}")
def hello(name: str)-> dict[str, str]:
    return {"message": f"Hello, {name}!"}

@app.get("/double/{n}")
def double(n: int) -> dict[str, int]:
    return {"result": n * 2}

@app.get("/convert")
def convert(amount: Decimal, 
            rate: Decimal = Query(default=Decimal("1"), gt=0)) -> dict[str, Decimal]:
    result = amount * rate
    return {"result": round(result, 2)}


# ---------- Tasks 4–9: invoices ----------
class InvoiceIn(BaseModel):
    vendor: str = Field(min_length=1)
    amount: Decimal = Field(gt=0, decimal_places=2)
    currency: Literal["EUR", "PLN", "USD"]
    due_date: date


class InvoiceOut(BaseModel):
    id: int
    vendor: str
    amount: Decimal
    currency: str
    due_date: date
    status: Literal["open", "paid"]


_INVOICES: dict[int, dict] = {}
_ids = count(1)

@app.post("/invoices", status_code=status.HTTP_201_CREATED)
def create_invoice(invoice: InvoiceIn) -> InvoiceOut:
    invoice_id = next(_ids)
    record = {**invoice.model_dump(), "id": invoice_id, "status": "open", "approver_email": "approver@example.com"}
    _INVOICES[invoice_id] = record
    return InvoiceOut(**record)

def _get_or_404(invoice_id: int) -> dict:
    if invoice_id not in _INVOICES:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
    return _INVOICES[invoice_id]

@app.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int) -> InvoiceOut:
    return InvoiceOut(**_get_or_404(invoice_id))

@app.get("/invoices")
def list_invoices(currency: Literal["EUR", "PLN", "USD"] | None = None,
                  limit: int = Query(default=10, ge=1, le=50)) -> list[InvoiceOut]:
    rows = [r for r in _INVOICES.values() if currency is None or r["currency"] == currency]
    return [InvoiceOut(**r) for r in rows[:limit]]


@app.post("/invoices/{invoice_id}/pay")
def pay_invoice(invoice_id: int) -> InvoiceOut:
    record = _get_or_404(invoice_id)
    if record["status"] == "paid":
        raise HTTPException(status_code=409, detail=f"Invoice {invoice_id} is already paid")
    record["status"] = "paid"
    return InvoiceOut(**record)


@app.delete("/invoices/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice(invoice_id: int) -> None:
    _get_or_404(invoice_id)
    del _INVOICES[invoice_id]

# TODO Task 4: POST /invoices → 201; store the invoice with a new id, status "open",
#              and an internal field "approver_email": "approver@example.com"; return InvoiceOut
# TODO Task 5: GET /invoices/{invoice_id} → the invoice, or 404 "Invoice <id> not found"
# TODO Task 6: GET /invoices?currency=PLN&limit=10 → list of invoices
#              currency optional (EUR/PLN/USD only); limit default 10, between 1 and 50
# TODO Task 7: POST /invoices/{invoice_id}/pay → status "paid"; paying again → 409
# TODO Task 8: make sure approver_email NEVER appears in any response
# TODO Task 9: DELETE /invoices/{invoice_id} → 204 with no body; unknown id → 404

client = TestClient(app)                 
response = client.get("/invoices?currency=PLN")

print(response.status_code)
print(response.json())

"""Business logic: totals per GL account and a balance check."""
from decimal import Decimal


def total_by_gl(lines: list[dict]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for line in lines:
        gl = line["gl_account"]
        totals[gl] = totals.get(gl, Decimal("0")) + line["amount"]
    return totals


def is_balanced(lines: list[dict]) -> bool:
    return sum((line["amount"] for line in lines), Decimal("0")) == 0
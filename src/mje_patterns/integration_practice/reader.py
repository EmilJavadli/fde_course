"""Read journal lines from a CSV file."""
import csv
from decimal import Decimal
from pathlib import Path


def read_journals(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["amount"] = Decimal(row["amount"])     # Text from the file → Decimal
    return rows
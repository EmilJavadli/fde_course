"""Write the summary to a CSV file."""
import csv
from decimal import Decimal
from pathlib import Path


def write_summary(totals: dict[str, Decimal], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)       # Create the folder if needed
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["gl_account", "total"])
        for gl in sorted(totals):
            writer.writerow([gl, totals[gl]])

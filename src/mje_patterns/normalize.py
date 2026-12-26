"""Turn a customer's messy table into OUR standard table. Pure Python: no HTTP."""
import io
import math
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from mje_patterns.formats import STANDARD_COLUMNS, CustomerFormat

SOURCE_ROW = "_source_row"          # Row number in the ORIGINAL file, for error reports


class MappingError(ValueError):
    """The file's STRUCTURE is unusable (no header, missing columns, unreadable file)."""


@dataclass
class RowIssue:
    row: int
    column: str
    value: str
    problem: str


@dataclass
class NormalizedData:
    df: pd.DataFrame                                   # Clean rows, standard columns and types
    issues: list[RowIssue] = field(default_factory=list)
    skipped_rows: int = 0


# ---------------------------------------------------------------- small helpers
def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def _header_key(text: Any) -> str:
    """'  GL  account ' → 'gl account': compare headers ignoring case and extra spaces."""
    return " ".join(str(text).split()).lower()


# ---------------------------------------------------------------- value parsers
def parse_doc_id(value: Any, fmt: CustomerFormat) -> str:
    if _is_empty(value):
        raise ValueError("empty")
    if isinstance(value, float) and value.is_integer():
        value = int(value)                             # 2.0 → 2
    return str(value).strip()


def normalize_gl(value: Any, fmt: CustomerFormat) -> str:
    if _is_empty(value):
        raise ValueError("empty")
    if isinstance(value, float) and value.is_integer():
        value = int(value)                             # Excel number 110000.0 → 110000
    text = str(value).strip()
    if not text.isdigit():
        raise ValueError("must contain digits only")
    if len(text) > fmt.gl_length:
        raise ValueError(f"longer than {fmt.gl_length} digits")
    return text.zfill(fmt.gl_length)                   # 110000 → 0000110000


def parse_amount(value: Any, fmt: CustomerFormat) -> Decimal:
    if _is_empty(value):
        raise ValueError("empty")
    if isinstance(value, bool):
        raise ValueError("not a number")
    if isinstance(value, (int, Decimal)):
        return Decimal(value)                          # Real Excel NUMBER cell: no text parsing
    if isinstance(value, float):
        return Decimal(str(value))                     # str() avoids float noise: 1234.5 → '1234.5'

    text = str(value).strip().replace("\u00a0", " ")   # Excel often uses non-breaking spaces
    negative = False
    # TODO Task 1: handle (1.234,56) and 1.234,56- as negative amounts
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1].strip()
        
    if text.endswith("-"):
        negative, text = True, text[:-1].strip()
        
    if text.startswith("-"):
        negative, text = True, text[1:].strip()

    if fmt.thousands_separator:
        text = text.replace(fmt.thousands_separator, "")
    text = text.replace(fmt.decimal_separator, ".")

    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError("not a number") from None
    if not amount.is_finite():
        raise ValueError("not a number")
    return -amount if negative else amount


EXCEL_EPOCH = date(1899, 12, 30)


def parse_date(value: Any, fmt: CustomerFormat) -> date:
    if _is_empty(value):
        raise ValueError("empty")
    if isinstance(value, datetime):                    # Excel DATE cell (also pandas Timestamp)
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 20_000 <= value <= 80_000:                  # Excel serial number (≈ 1954–2119)
            return EXCEL_EPOCH + timedelta(days=int(value))
        raise ValueError("number is not a plausible Excel date")
    try:
        return datetime.strptime(str(value).strip(), fmt.date_format).date()
    except ValueError:
        raise ValueError(f"does not match date format {fmt.date_format}") from None


PARSERS = {
    "doc_id": parse_doc_id,
    "gl_account": normalize_gl,
    "amount": parse_amount,
    "posting_date": parse_date,
}


# ---------------------------------------------------------------- structure
def map_columns(raw: pd.DataFrame, fmt: CustomerFormat) -> pd.DataFrame:
    """Rename the customer's headers to our standard names."""
    lookup = {_header_key(alias): standard
              for standard, aliases in fmt.columns.items() for alias in aliases}
    renamed = {col: lookup[_header_key(col)] for col in raw.columns if _header_key(col) in lookup}
    df = raw.rename(columns=renamed)

    missing = [c for c in STANDARD_COLUMNS if c not in df.columns]
    if missing:
        expected = {c: fmt.columns[c] for c in missing}
        raise MappingError(f"Missing columns {missing}; accepted headers: {expected}")
    if SOURCE_ROW not in df.columns:
        df[SOURCE_ROW] = df.index + 2                  # CSV-style: row 1 is the header
    return df[[*STANDARD_COLUMNS, SOURCE_ROW]]


def find_header_row(raw: pd.DataFrame, fmt: CustomerFormat, max_scan: int = 20) -> int:
    """Find the first row (0-based) whose cells contain an accepted header for EVERY column."""
    for i in range(min(len(raw), max_scan)):
        cells = {_header_key(v) for v in raw.iloc[i] if not _is_empty(v)}
        if all(any(_header_key(a) in cells for a in aliases) for aliases in fmt.columns.values()):
            return i
    raise MappingError(f"No header row found in the first {max_scan} rows")


def read_excel_rows(content: bytes, fmt: CustomerFormat) -> pd.DataFrame:
    """Read an .xlsx file, keeping each cell's ORIGINAL type (number, text, date)."""
    try:
        raw = pd.read_excel(io.BytesIO(content), sheet_name=fmt.sheet_name,
                            header=None, dtype=object)
    except (ValueError, KeyError, zipfile.BadZipFile) as e:
        raise MappingError(f"Could not read Excel file: {e}") from None

    header_idx = find_header_row(raw, fmt)
    data = raw.iloc[header_idx + 1:].copy()
    data.columns = [str(c).strip() if not _is_empty(c) else f"_unnamed_{i}"
                    for i, c in enumerate(raw.iloc[header_idx])]
    data = data.dropna(how="all")                      # Fully blank rows
    data[SOURCE_ROW] = data.index + 1                  # 0-based position → Excel row number
    return data


# ---------------------------------------------------------------- the main step
# TODO Task 2: write _is_summary_row(record) -> bool
def _is_summary_row(record: dict[str, Any]) -> bool:
    """Determine if a row is a summary row (all numeric columns are empty)."""
    doc = record["doc_id"]
    return _is_empty(doc) or str(doc).strip().lower().startswith(("total", "suma"))

def normalize(raw: pd.DataFrame, fmt: CustomerFormat) -> NormalizedData:
    df = map_columns(raw, fmt)
    rows: list[dict] = []
    issues: list[RowIssue] = []
    skipped = 0

    for record in df.to_dict("records"):
        # TODO Task 2: skip summary rows (count them in `skipped`)
        is_summary = _is_summary_row(record)
        if is_summary:
            skipped += 1
            continue

        clean: dict[str, Any] = {}
        row_issues: list[RowIssue] = []
        for column, parser in PARSERS.items():
            try:
                clean[column] = parser(record[column], fmt)
            except ValueError as e:
                shown = "" if _is_empty(record[column]) else str(record[column])
                row_issues.append(RowIssue(int(record[SOURCE_ROW]), column, shown, str(e)))

        if row_issues:
            issues.extend(row_issues)
        else:
            rows.append(clean)

    return NormalizedData(df=pd.DataFrame(rows, columns=list(STANDARD_COLUMNS)),
                          issues=issues, skipped_rows=skipped)
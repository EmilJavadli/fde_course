"""Turn the bytes of an uploaded CSV file into a checked DataFrame. No web code here."""
import csv
import io

import pandas as pd

REQUIRED_COLUMNS = {"doc_id", "gl_account"}


class InvalidUpload(ValueError):
    """The file can't be used. The message is safe to show to the client."""


def parse_journal_csv(content: bytes) -> pd.DataFrame:
    # TODO Task 2: reject empty files (no content, or only whitespace) with InvalidUpload("File is empty")
    if not content.strip():
        raise InvalidUpload("File is empty")

    try:
        text = content.decode("utf-8-sig")                        # utf-8-sig also removes Excel's BOM
    except UnicodeDecodeError:
        raise InvalidUpload("File must be UTF-8 encoded") from None

    try:
        df = pd.read_csv(io.StringIO(text), dtype=str, sep=None, engine="python")            # dtype=str keeps leading zeros
        # TODO Task 1: also accept files separated by ";"
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error):
        raise InvalidUpload("File is not a readable CSV") from None

    df.columns = df.columns.str.strip()
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise InvalidUpload(f"Missing required columns: {sorted(missing)}")
    if df.empty:
        raise InvalidUpload("File has no data rows")
    return df
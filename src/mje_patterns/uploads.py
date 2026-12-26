"""HTTP-side checks for uploaded files: name, size, then parsing."""
import pandas as pd
from fastapi import HTTPException, UploadFile

from mje_patterns.config import Settings
from mje_patterns.csv_input import InvalidUpload, parse_journal_csv


def read_csv_upload(file: UploadFile, settings: Settings) -> pd.DataFrame:
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Only .csv files are accepted")

    max_bytes = settings.max_upload_bytes
    content = file.file.read(max_bytes + 1)                      # Read at most one byte too many
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File is larger than {max_bytes} bytes")

    try:
        return parse_journal_csv(content)
    except InvalidUpload as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
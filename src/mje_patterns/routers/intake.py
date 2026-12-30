"""Run one scan of the intake inbox. Safe to call from several replicas at once."""
from fastapi import APIRouter, Depends

from mje_patterns.dependencies import (FileStorageDep, IntakeStoreDep, SettingsDep, StoreDep,
                                       require_api_key)
from mje_patterns.fingerprints import analyze
from mje_patterns.formats import FORMATS
from mje_patterns.intake import scan_inbox
from mje_patterns.normalize import NormalizedData

router = APIRouter(prefix="/intake", tags=["intake"], dependencies=[Depends(require_api_key)])


@router.post("/scan")
def scan(storage: FileStorageDep, intake: IntakeStoreDep, results: StoreDep,
         settings: SettingsDep) -> dict:
    def save_analysis(data: NormalizedData, file_name: str, sha256: str) -> None:
        result = analyze(data.df, settings.min_occurrences)
        # Idempotent: the same file content can never create two analyses
        results.save(result, idempotency_key=f"file:{sha256}")

    fmt = FORMATS[settings.intake_format]
    records = scan_inbox(storage, intake, fmt, save_analysis, max_bytes=settings.max_upload_bytes)
    return {
        "handled": len(records),
        "files": [{"file_name": r.file_name, "status": r.status, "rows": r.rows,
                   "message": r.message} for r in records],
    }
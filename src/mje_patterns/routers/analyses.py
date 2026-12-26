"""Endpoints for creating and reading analyses."""
import logging
from fastapi import Depends, Header
from typing import Annotated

from mje_patterns import api
import pandas as pd
from fastapi import APIRouter, HTTPException, Query, status
from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile, status

from mje_patterns.dependencies import SettingsDep, StoreDep, PageDep, require_api_key
from mje_patterns.fingerprints import analyze
from mje_patterns.models import CoverageResult
from mje_patterns.schemas import AnalysisCreated, AnalysisRequest
from mje_patterns.uploads import read_csv_upload


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analyses", tags=["analyses"], dependencies=[Depends(require_api_key)])


@router.post("", status_code=status.HTTP_201_CREATED)
def create_analysis(request: AnalysisRequest, store: StoreDep, settings: SettingsDep,
                    idempotency_key: Annotated[str | None, Header(max_length=100)] = None) -> AnalysisCreated:
    if idempotency_key is not None:
        existing_id = store.find_by_key(idempotency_key)
        if existing_id is not None:
            logger.info("Idempotent replay for key; returning analysis %s", existing_id)
            return AnalysisCreated(analysis_id=existing_id, result=store.get(existing_id))
    min_occurrences = request.min_occurrences or settings.min_occurrences
    df = pd.DataFrame([line.model_dump() for line in request.lines])
    result = analyze(df, min_occurrences)

    analysis_id = store.save(result, idempotency_key=idempotency_key)
    logger.info("Created analysis %s for %d lines", analysis_id, len(request.lines))
    return AnalysisCreated(analysis_id=analysis_id, result=result)

@router.post("/upload", status_code=status.HTTP_201_CREATED)
def upload_analysis(file: UploadFile, store: StoreDep, settings: SettingsDep,
                    min_occurrences: Annotated[int | None, Form(ge=2)] = None) -> AnalysisCreated:
    df = read_csv_upload(file, settings)
    result = analyze(df, min_occurrences or settings.min_occurrences)
    analysis_id = store.save(result)
    logger.info("Created analysis %s from upload %s (%d rows)", analysis_id, file.filename, len(df))
    return AnalysisCreated(analysis_id=analysis_id, result=result)


@router.get("/{analysis_id}")
def get_analysis(analysis_id: str, store: StoreDep) -> CoverageResult:
    result = store.get(analysis_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Analysis {analysis_id} not found")
    return result


@router.get("")
def list_analyses(store: StoreDep, page: PageDep) -> list[str]:
    return store.list_ids(limit=page.limit, offset=page.offset)

@router.delete("/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(analysis_id: str, store: StoreDep)-> None:
    if not store.delete(analysis_id):
        raise HTTPException(status_code=404, detail=f"Analysis {analysis_id} not found")


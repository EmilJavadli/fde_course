"""Request and response contracts for the HTTP API."""
from datetime import date
from typing import Literal
from decimal import Decimal

from pydantic import BaseModel, Field

from mje_patterns.models import CoverageResult


class JournalLineIn(BaseModel):
    doc_id: str = Field(min_length=1)
    gl_account: str = Field(pattern=r"^\d{6,10}$")
    amount: Decimal
    posting_date: date


class AnalysisRequest(BaseModel):
    lines: list[JournalLineIn] = Field(min_length=1, max_length=100_000)
    min_occurrences: int | None = Field(default=None, ge=2)   # None → use the configured default


class AnalysisCreated(BaseModel):
    analysis_id: str
    result: CoverageResult


class JobStatus(BaseModel):
    job_id: str
    status: Literal["pending", "running", "done", "failed"]
    analysis_id: str | None = None
    error: str | None = None
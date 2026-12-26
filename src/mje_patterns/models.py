"""Data contracts for journal analysis."""
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class JournalLine(BaseModel):
    doc_id: str
    gl_account: str = Field(min_length=6, max_length=10)
    amount: Decimal
    posting_date: date

    @field_validator("gl_account")
    @classmethod
    def gl_must_be_digits(cls, value: str) -> str:
        if not value.isdigit():
            raise ValueError("GL account must contain digits only")
        return value


class CoverageResult(BaseModel):
    total_documents: int = Field(ge=0)
    recurring_documents: int = Field(ge=0)
    coverage: float = Field(ge=0, le=1)
    min_occurrences: int

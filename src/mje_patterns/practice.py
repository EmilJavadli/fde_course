from pydantic import BaseModel, ConfigDict, Field, field_validator, ValidationError, computed_field, model_validator
from typing import Any
from decimal import Decimal
from datetime import date
from typing import Literal
import re
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict, BaseSettings
import pandas as pd

class JournalLine(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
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
    
class VendorInvoice(BaseModel):
    invoice_id: str = Field(pattern=r"^INV-\d{6}$")
    amount: Decimal = Field(gt=0, decimal_places=2)
    currency: Literal["EUR", "PLN", "USD"]
    due_date: date

class NormalizedLine(BaseModel):
    gl_account: str = Field(pattern=r"^\d{10}$")

    @field_validator("gl_account", mode="before")
    @classmethod
    def normalize_gl(cls, value: Any) -> Any:
        if value is None:
            return value                      # Let pydantic report "missing/invalid" itself

        text = str(value).strip()             # 110000 → "110000", " 110000 " → "110000"
        text = text.removesuffix(".0")        # "110000.0" → "110000" (Excel artifact)

        if not text:
            raise ValueError("GL account is empty")

        return text.zfill(10)                 # "110000" → "0000110000" (SAP ALPHA format)


class SapLine(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    gl_account: str = Field(alias="HKONT")
    amount: Decimal = Field(alias="WRBTR", gt=0)
    dc_indicator: Literal["S", "H"] = Field(alias="SHKZG")
    

    @computed_field
    @property
    def signed_amount(self) -> Decimal:
        return self.amount if self.dc_indicator == "S" else -self.amount

class SapDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    company_code: str = Field(alias="BUKRS", pattern=r"^[A-Z0-9]{4}$")
    doc_type: Literal["SA", "KR", "DR", "AB"] = Field(alias="BLART")
    posting_date: date = Field(alias="BUDAT")
    lines: tuple[SapLine, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def check_balanced(self) -> "SapDocument":
        total = sum(line.signed_amount for line in self.lines)
        if total != 0:
            raise ValueError(
                f"Document in {self.company_code} posted {self.posting_date} "
                f"does not balance: difference {total}"
            )
        return self

# Matches an optional ```json ... ``` fence around the whole response
FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)

class JournalClassification(BaseModel):
    """Structured classification returned by the LLM (strict: no extra fields)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category: Literal["accrual", "reclass", "fx_revaluation", "correction", "other"]
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=20)
    automatable: bool


def parse_llm_output(raw: str) -> JournalClassification:
    """Remove a surrounding code fence (if any) and validate the JSON text."""
    text = raw.strip()
    match = FENCE.match(text)
    if match:
        text = match.group(1)
    return JournalClassification.model_validate_json(text)


def build_repair_prompt(error: ValidationError) -> str:
    """Turn validation errors into precise instructions for the LLM's next attempt."""
    lines = ["Your previous answer was invalid. Fix these errors:"]
    for err in error.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "(whole response)"
        lines.append(f"- {loc}: {err['msg']}")
    lines.append("Return only the corrected JSON object, with no extra text.")
    return "\n".join(lines)


class RefactorySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REFACTORY_", 
                                      env_file=".env", 
                                      extra="ignore")

    model_endpoint: str
    api_token: SecretStr

    timeout_seconds: int = Field(default=30, ge=1, le=300)
    temperature: float = Field(default=0.0, ge=0, le=1)


def validate_rows(df: pd.DataFrame) -> tuple[list[JournalLine], pd.DataFrame]:
    valid_rows: list[JournalLine] = []
    invalid_rows: list[dict[str, Any]] = []
    for idx, record in zip(df.index, df.to_dict("records")):
        try:
            valid_rows.append(JournalLine(**record))
        except ValidationError as e:
            for err in e.errors():
                invalid_rows.append({
                    "row": idx,
                    "field": ".".join(str(part) for part in err["loc"]),
                    "error": err["msg"]
                })
    report = pd.DataFrame(invalid_rows)
    return valid_rows, report

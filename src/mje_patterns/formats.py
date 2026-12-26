"""Customer file formats: how each customer's export maps to OUR standard columns."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

STANDARD_COLUMNS = ("doc_id", "gl_account", "amount", "posting_date")


class CustomerFormat(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    sheet_name: str | int = 0                         # Excel only: sheet name or position
    columns: dict[str, list[str]]                     # standard column → accepted header names
    decimal_separator: Literal[".", ","] = "."
    thousands_separator: Literal["", ".", ",", " "] = ""
    date_format: str = "%Y-%m-%d"                     # for dates stored as TEXT
    gl_length: int = Field(default=10, ge=1, le=20)

    @model_validator(mode="after")
    def check_consistency(self) -> "CustomerFormat":
        if self.decimal_separator == self.thousands_separator:
            raise ValueError("decimal and thousands separators must differ")
        missing = set(STANDARD_COLUMNS) - set(self.columns)
        if missing:
            raise ValueError(f"columns mapping is missing: {sorted(missing)}")
        return self


# A Polish SAP export opened in Excel
SAP_PL_FORMAT = CustomerFormat(
    name="sap_pl",
    sheet_name="Export",
    columns={
        "doc_id": ["Doc No", "Document Number", "BELNR"],
        "gl_account": ["GL Account", "G/L Account", "HKONT"],
        "amount": ["Amount", "Amount in LC", "DMBTR"],
        "posting_date": ["Posting Date", "BUDAT"],
    },
    decimal_separator=",",
    thousands_separator=".",
    date_format="%d.%m.%Y",
)

US_FORMAT = CustomerFormat(
    name="us_erp",
    sheet_name="Export",
    columns={
        "doc_id": ["Doc No", "Document Number", "BELNR"],
        "gl_account": ["Account", "GL Account", "G/L Account", "HKONT"],
        "amount": ["Amount (USD)", "Amount", "Amount in LC", "DMBTR"],
        "posting_date": ["Posting Date", "BUDAT", "Date"],
    },
    decimal_separator=".",
    thousands_separator=",",
    date_format="%m/%d/%Y",
)

# TODO Task 3: add a US_FORMAT and register it below
FORMATS: dict[str, CustomerFormat] = {SAP_PL_FORMAT.name: SAP_PL_FORMAT,
                                      US_FORMAT.name: US_FORMAT}
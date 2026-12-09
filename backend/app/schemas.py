"""Pydantic models: the extraction contract and the API request/response shapes."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

EXTRACTABLE_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)


# ---------- Extraction contract (what the LLM must return) ----------
# Amounts are strings ("1234.50") so they round-trip exactly into Decimal.
# Every field is nullable: the model must return null instead of guessing.


class LineItemOut(BaseModel):
    description: str | None
    quantity: str | None
    unit_price: str | None
    amount: str | None


class FieldEvidence(BaseModel):
    field: Literal[
        "invoice_number", "invoice_date", "supplier_name", "customer_name",
        "subtotal", "tax", "total", "currency",
    ]
    source_text: str = Field(description="Exact text copied from the document that supports the value")
    confidence: Literal["high", "medium", "low"]


class InvoiceExtraction(BaseModel):
    invoice_number: str | None
    invoice_date: str | None = Field(description="ISO 8601 date YYYY-MM-DD, or null")
    supplier_name: str | None
    customer_name: str | None
    subtotal: str | None
    tax: str | None
    total: str | None
    currency: str | None = Field(description="ISO 4217 code such as USD, BDT, EUR, or null")
    line_items: list[LineItemOut]
    evidence: list[FieldEvidence]
    notes: str | None = Field(description="Anything ambiguous or unreadable, otherwise null")


class ExtractionBatch(BaseModel):
    invoices: list[InvoiceExtraction]


# ---------- API ----------


class LineItem(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    severity: str
    field: str | None
    message: str


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field: str
    old_value: str | None
    new_value: str | None
    corrected_by: str
    created_at: datetime


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    document_id: UUID
    source_ref: str | None
    page_start: int | None
    page_end: int | None
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    customer_name: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    currency: str | None
    line_items: list[dict]
    field_confidence: dict
    extractor: str
    needs_review: bool
    version: int
    issues: list[IssueOut] = []
    corrections: list[CorrectionOut] = []


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    stage: str
    status: str
    message: str | None
    duration_ms: int | None
    created_at: datetime


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    filename: str
    file_type: str
    size_bytes: int
    status: str
    progress: float
    page_count: int | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    invoice_count: int = 0
    issue_count: int = 0


class DocumentDetail(DocumentSummary):
    invoices: list[InvoiceOut] = []
    events: list[EventOut] = []
    pages: list[dict] = []


class InvoicePatch(BaseModel):
    """Manual correction. Only provided fields are changed."""

    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[LineItem] | None = None
    corrected_by: str = "reviewer"


class SearchHit(BaseModel):
    document_id: UUID
    filename: str
    invoice_id: UUID | None = None
    snippet: str
    score: float
    page_number: int | None = None


class ReconcileRequest(BaseModel):
    left_document_id: UUID
    right_document_id: UUID


class FieldDiff(BaseModel):
    field: str
    left: str | None
    right: str | None


class ReconcileMatch(BaseModel):
    invoice_number: str
    left_invoice_id: UUID | None
    right_invoice_id: UUID | None
    status: Literal["match", "mismatch", "missing_left", "missing_right"]
    differences: list[FieldDiff] = []


class ReconcileResult(BaseModel):
    matched: int
    mismatched: int
    missing_left: int
    missing_right: int
    results: list[ReconcileMatch]

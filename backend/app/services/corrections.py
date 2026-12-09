"""Manual corrections: apply, audit, and re-validate."""

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Correction, DocStatus, Invoice, Severity, ValidationIssue
from app.pipeline.normalize import NormalizedInvoice
from app.pipeline.validate import dedupe_key, needs_review, validate
from app.schemas import InvoicePatch
from app.services.processing import _find_duplicates

FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency")


def _fmt(v: object) -> str | None:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return f"{v:.2f}"
    return str(v)


def apply_correction(db: Session, inv: Invoice, patch: InvoicePatch) -> Invoice:
    changes = patch.model_dump(exclude_unset=True)
    by = changes.pop("corrected_by", "reviewer")
    for field, new in changes.items():
        if field == "line_items":
            new = [{k: _fmt(v) if k != "description" else v for k, v in li.items()} for li in new]
            old = inv.line_items
            if old != new:
                db.add(Correction(invoice_id=inv.id, field=field, old_value=str(old), new_value=str(new), corrected_by=by))
                inv.line_items = new
            continue
        old = getattr(inv, field)
        if _fmt(old) != _fmt(new):
            db.add(Correction(invoice_id=inv.id, field=field, old_value=_fmt(old), new_value=_fmt(new), corrected_by=by))
            setattr(inv, field, new)
            inv.field_confidence = {**inv.field_confidence, field: "verified"}

    revalidate(db, inv)
    inv.version += 1
    db.commit()
    db.refresh(inv)
    return inv


def revalidate(db: Session, inv: Invoice) -> None:
    norm = NormalizedInvoice(
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date if isinstance(inv.invoice_date, date) else None,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=Decimal(inv.subtotal) if inv.subtotal is not None else None,
        tax=Decimal(inv.tax) if inv.tax is not None else None,
        total=Decimal(inv.total) if inv.total is not None else None,
        currency=inv.currency,
        line_items=inv.line_items,
        field_confidence={k: v for k, v in inv.field_confidence.items() if v != "verified"},
    )
    inv.dedupe_key = dedupe_key(norm)
    dupes = _find_duplicates(db, inv.dedupe_key, {inv.id}, inv.document.file_type)
    issues = validate(norm, duplicate_of=dupes)
    inv.issues.clear()
    db.flush()
    inv.issues.extend(
        ValidationIssue(code=i.code, severity=Severity(i.severity), field=i.field, message=i.message) for i in issues
    )
    inv.needs_review = needs_review(issues)

    doc = inv.document
    if doc.status in (DocStatus.completed, DocStatus.needs_review):
        doc.status = DocStatus.needs_review if any(i.needs_review for i in doc.invoices) else DocStatus.completed

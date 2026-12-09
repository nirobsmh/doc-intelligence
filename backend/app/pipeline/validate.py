"""Validation rules. Each returns Issue objects; any error (or low-confidence field) => manual review."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.config import get_settings
from app.pipeline.normalize import NormalizedInvoice

REQUIRED = ("invoice_number", "invoice_date", "supplier_name", "total")
RECOMMENDED = ("customer_name", "currency", "subtotal")


@dataclass
class Issue:
    code: str
    severity: str  # error | warning
    message: str
    field: str | None = None


def _tol() -> Decimal:
    return Decimal(str(get_settings().amount_tolerance))


def dedupe_key(inv: NormalizedInvoice) -> str | None:
    if not inv.invoice_number:
        return None
    number = re.sub(r"[^a-z0-9]", "", inv.invoice_number.lower())
    if inv.supplier_name:
        supplier = re.sub(r"[^a-z0-9]", "", inv.supplier_name.lower())[:40]
        return f"{supplier}|{number}"
    return f"?|{number}|{inv.total}"


def validate(inv: NormalizedInvoice, duplicate_of: list[str] | None = None) -> list[Issue]:
    issues: list[Issue] = []
    tol = _tol()

    for f in REQUIRED:
        if getattr(inv, f) is None and f not in inv.parse_errors:
            issues.append(Issue("missing_field", "error", f"Required field '{f}' is missing", f))
    for f in RECOMMENDED:
        if getattr(inv, f) is None and f not in inv.parse_errors:
            issues.append(Issue("missing_field", "warning", f"Field '{f}' is missing", f))

    for f, raw in inv.parse_errors.items():
        issues.append(Issue("invalid_value", "error", f"Could not parse {f} from {raw!r}", f))

    for f in ("subtotal", "tax", "total"):
        v = getattr(inv, f)
        if v is not None and v < 0:
            issues.append(Issue("negative_amount", "warning", f"{f} is negative ({v}); credit note?", f))

    # subtotal + tax = total
    if inv.subtotal is not None and inv.total is not None:
        expected = inv.subtotal + (inv.tax or Decimal(0))
        if abs(expected - inv.total) > tol:
            issues.append(
                Issue("total_mismatch", "error", f"subtotal + tax = {expected} but total = {inv.total}", "total")
            )
    if inv.tax is not None and inv.subtotal not in (None, Decimal(0)) and inv.tax > inv.subtotal * Decimal("0.5"):
        issues.append(Issue("suspicious_tax", "warning", f"Tax {inv.tax} is over 50% of subtotal {inv.subtotal}", "tax"))

    # line items
    amounts: list[Decimal] = []
    for i, li in enumerate(inv.line_items, start=1):
        q, u, a = (Decimal(li[k]) if li.get(k) is not None else None for k in ("quantity", "unit_price", "amount"))
        if a is not None:
            amounts.append(a)
        if q is not None and u is not None and a is not None and abs(q * u - a) > tol:
            issues.append(
                Issue("line_item_mismatch", "warning", f"Line {i}: {q} x {u} = {q * u}, but amount is {a}", "line_items")
            )
        if li.get("parse_errors"):
            issues.append(Issue("invalid_value", "warning", f"Line {i}: unreadable {', '.join(li['parse_errors'])}", "line_items"))
    if amounts and len(amounts) == len(inv.line_items):
        line_sum = sum(amounts, Decimal(0))
        target = inv.subtotal if inv.subtotal is not None else (
            inv.total - (inv.tax or Decimal(0)) if inv.total is not None else None
        )
        if target is not None and abs(line_sum - target) > tol:
            label = "subtotal" if inv.subtotal is not None else "total - tax"
            issues.append(
                Issue("line_items_sum_mismatch", "error", f"Line items sum to {line_sum} but {label} is {target}", "line_items")
            )

    if inv.invoice_date is not None:
        if inv.invoice_date > date.today() + timedelta(days=1):
            issues.append(Issue("future_date", "warning", f"Invoice date {inv.invoice_date} is in the future", "invoice_date"))
        elif inv.invoice_date.year < 2000:
            issues.append(Issue("implausible_date", "warning", f"Invoice date {inv.invoice_date} looks wrong", "invoice_date"))

    for f in inv.ungrounded:
        issues.append(
            Issue("ungrounded_value", "warning", f"Value for '{f}' was not found in the document text; verify it", f)
        )
    for f, conf in inv.field_confidence.items():
        if conf == "low" and f not in inv.ungrounded:
            issues.append(Issue("low_confidence", "warning", f"Low confidence in '{f}'", f))

    for other in duplicate_of or []:
        issues.append(Issue("duplicate_invoice", "error", f"Same supplier and invoice number as {other}", "invoice_number"))

    return issues


def needs_review(issues: list[Issue]) -> bool:
    return any(i.severity == "error" or i.code in ("ungrounded_value", "low_confidence") for i in issues)

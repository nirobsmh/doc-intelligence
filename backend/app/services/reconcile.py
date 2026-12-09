"""Cross-verification between two documents (PDF<->PDF, PDF<->Excel).

Invoices are matched on normalized invoice number; matched pairs are compared field by field.
"""

import re
from decimal import Decimal

from app.config import get_settings
from app.models import Invoice
from app.schemas import FieldDiff, ReconcileMatch, ReconcileResult

COMPARE = ("invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency")


def _key(no: str | None) -> str | None:
    return re.sub(r"[^a-z0-9]", "", no.lower()) if no else None


def _text_eq(a: str | None, b: str | None) -> bool:
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    return norm(a) == norm(b)


def _equal(field: str, a: object, b: object) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if field in ("subtotal", "tax", "total"):
        return abs(Decimal(a) - Decimal(b)) <= Decimal(str(get_settings().amount_tolerance))
    if field in ("supplier_name", "customer_name", "currency"):
        return _text_eq(str(a), str(b))
    return a == b


def reconcile(left: list[Invoice], right: list[Invoice]) -> ReconcileResult:
    lmap = {_key(i.invoice_number): i for i in left if _key(i.invoice_number)}
    rmap = {_key(i.invoice_number): i for i in right if _key(i.invoice_number)}
    results: list[ReconcileMatch] = []
    for key in sorted(lmap.keys() | rmap.keys()):
        l, r = lmap.get(key), rmap.get(key)
        if l is None or r is None:
            results.append(
                ReconcileMatch(
                    invoice_number=(l or r).invoice_number, left_invoice_id=l.id if l else None,
                    right_invoice_id=r.id if r else None, status="missing_left" if l is None else "missing_right",
                )
            )
            continue
        diffs = [
            FieldDiff(field=f, left=None if getattr(l, f) is None else str(getattr(l, f)),
                      right=None if getattr(r, f) is None else str(getattr(r, f)))
            for f in COMPARE
            if not _equal(f, getattr(l, f), getattr(r, f))
        ]
        results.append(
            ReconcileMatch(invoice_number=l.invoice_number, left_invoice_id=l.id, right_invoice_id=r.id,
                           status="mismatch" if diffs else "match", differences=diffs)
        )
    count = lambda s: sum(1 for x in results if x.status == s)  # noqa: E731
    return ReconcileResult(matched=count("match"), mismatched=count("mismatch"), missing_left=count("missing_left"),
                           missing_right=count("missing_right"), results=results)

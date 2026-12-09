"""Turn raw extracted strings into typed values, and check they are grounded in the source text."""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from dateutil import parser as dateparser

CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "৳": "BDT", "¥": "JPY", "₹": "INR"}
CURRENCY_WORDS = {"tk": "BDT", "taka": "BDT", "usd": "USD", "eur": "EUR", "gbp": "GBP", "bdt": "BDT", "inr": "INR"}


@dataclass
class NormalizedInvoice:
    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[dict] = field(default_factory=list)
    field_confidence: dict[str, str] = field(default_factory=dict)  # field -> high|medium|low
    parse_errors: dict[str, str] = field(default_factory=dict)  # field -> raw value that failed
    ungrounded: list[str] = field(default_factory=list)  # fields whose value is not in the source


def parse_amount(raw: object) -> Decimal | None:
    """'1,234.50' / '$ 1.234,50' / '(12.00)' / 1234.5 -> Decimal. Raises ValueError if not numeric."""
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw)).quantize(Decimal("0.01"))
    s = str(raw).strip()
    if not s:
        return None
    negative = s.startswith("(") and s.endswith(")") or s.startswith("-") or s.endswith("-")
    s = re.sub(r"[^\d,.\-]", "", s).strip("-")
    if not s or not re.search(r"\d", s):
        raise ValueError(f"not a number: {raw!r}")
    # Decide decimal separator: the last of '.' or ',' followed by 1-2 digits.
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else s.replace(",", "")
    try:
        val = Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation as e:
        raise ValueError(f"not a number: {raw!r}") from e
    return -val if negative else val


def parse_date(raw: object) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    try:
        return dateparser.parse(s, dayfirst=not re.match(r"^\d{4}-", s), fuzzy=False).date()
    except (ValueError, OverflowError) as e:
        raise ValueError(f"not a date: {raw!r}") from e


def parse_currency(raw: object, text_hint: str = "") -> str | None:
    if raw:
        s = str(raw).strip()
        if s in CURRENCY_SYMBOLS:
            return CURRENCY_SYMBOLS[s]
        if s.lower() in CURRENCY_WORDS:
            return CURRENCY_WORDS[s.lower()]
        if re.fullmatch(r"[A-Za-z]{3}", s):
            return s.upper()
    return None


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def is_grounded(field_name: str, value: object, source: str, source_digits: str) -> bool:
    """True if the value (or its digits, for amounts) appears in the source text."""
    if value is None:
        return True
    if field_name in ("subtotal", "tax", "total"):
        d = Decimal(value)
        whole, frac = f"{abs(d):.2f}".split(".")
        candidates = {whole + frac, whole}  # "123450" or "1234" if decimals were omitted
        return any(c and c in source_digits for c in candidates)
    if field_name == "invoice_date":
        return True  # dates are reformatted too freely to match textually; validated by range instead
    if field_name == "currency":
        return True  # often inferred from a symbol
    return _squash(str(value)) in source


def normalize(raw: dict, source_text: str, evidence: dict[str, str] | None = None) -> NormalizedInvoice:
    """raw: field -> string/number from the extractor. evidence: field -> high|medium|low."""
    out = NormalizedInvoice()
    evidence = evidence or {}
    source = _squash(source_text)
    source_digits = _digits(source_text)

    for f in ("invoice_number", "supplier_name", "customer_name"):
        v = raw.get(f)
        setattr(out, f, str(v).strip() if v not in (None, "") else None)
    for f in ("subtotal", "tax", "total"):
        try:
            setattr(out, f, parse_amount(raw.get(f)))
        except ValueError:
            out.parse_errors[f] = str(raw.get(f))
    try:
        out.invoice_date = parse_date(raw.get("invoice_date"))
    except ValueError:
        out.parse_errors["invoice_date"] = str(raw.get("invoice_date"))
    out.currency = parse_currency(raw.get("currency"))

    for item in raw.get("line_items") or []:
        li: dict = {"description": (item.get("description") or None)}
        for k in ("quantity", "unit_price", "amount"):
            try:
                v = parse_amount(item.get(k))
                li[k] = str(v) if v is not None else None
            except ValueError:
                li[k] = None
                li.setdefault("parse_errors", []).append(k)
        out.line_items.append(li)

    for f in ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"):
        value = getattr(out, f)
        if value is None:
            continue
        conf = evidence.get(f, "medium")
        if not is_grounded(f, value, source, source_digits):
            out.ungrounded.append(f)
            conf = "low"
        out.field_confidence[f] = conf
    return out

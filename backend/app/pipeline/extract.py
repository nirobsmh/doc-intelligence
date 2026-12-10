"""Invoice field extraction.

- AnthropicExtractor: Claude with structured outputs (schema-validated JSON). Every field is
  nullable and each value must cite the text it came from; uncited values are downgraded later
  by the grounding check in normalize.py.
- OpenAIExtractor: the same prompt and schema through OpenAI structured outputs (strict JSON schema).
- HeuristicExtractor: regex-based fallback so the pipeline runs (and tests pass) without an API key.
"""

import base64
import logging
import re
from typing import Protocol

from app.config import get_settings
from app.pipeline.normalize import parse_amount
from app.schemas import ExtractionBatch, InvoiceExtraction

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You extract invoice data from business documents (invoices, receipts, bills).
The text may come from OCR and contain recognition errors.

Rules:
- Return one entry in `invoices` per distinct invoice or receipt in the text. Return an empty list if
  the text contains no invoice.
- Copy values exactly as printed. Never invent, infer, or compute a value that is not printed.
  If a field is absent, illegible, or ambiguous, return null for it and explain in `notes`.
- Amounts: plain decimal strings with a dot separator and no currency symbol or thousands
  separators, e.g. "1234.50". Negative amounts keep a leading minus.
- invoice_date: convert to YYYY-MM-DD only when the printed date is unambiguous; otherwise null.
- currency: ISO 4217 code when a symbol or code is printed (৳/Tk -> BDT, $ -> USD unless another
  dollar is stated); otherwise null.
- supplier_name is the party issuing the invoice; customer_name is the party billed.
- tax is the total tax/VAT/GST amount, not a rate.
- For every non-null field add an `evidence` entry with the exact source text and your confidence.
"""


class Extractor(Protocol):
    name: str

    def extract(self, text: str, images: list[bytes] | None = None) -> list[InvoiceExtraction]: ...


class AnthropicExtractor:
    def __init__(self) -> None:
        import anthropic

        settings = get_settings()
        self.model = settings.llm_model
        self.name = f"anthropic:{self.model}"
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None, max_retries=4)
        # The SDK only complains about missing credentials on the first request, which would
        # fail every job. Fail here instead so get_extractor() falls back to the heuristic.
        c = self.client
        if not (c.api_key or getattr(c, "auth_token", None) or getattr(c, "credentials", None)):
            raise RuntimeError("no Anthropic credentials configured (set ANTHROPIC_API_KEY)")

    def extract(self, text: str, images: list[bytes] | None = None) -> list[InvoiceExtraction]:
        content: list[dict] = []
        # Low-confidence OCR pages are also sent as images so the model can read them directly.
        for png in (images or [])[:5]:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(png).decode()},
                }
            )
        content.append({"type": "text", "text": f"<document>\n{text}\n</document>\n\nExtract every invoice in this document."})

        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": content}],
            output_format=ExtractionBatch,  # SDK turns the Pydantic model into a strict JSON schema
            output_config={"effort": "medium"},  # extraction is not reasoning-heavy; keeps latency/cost down
            # If the model declines a request, the API retries it on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise RuntimeError(f"Model declined to extract: {response.stop_details}")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Extraction output truncated (max_tokens); segment is too large")
        parsed = response.parsed_output
        if parsed is None:
            raise RuntimeError("Model returned no parseable output")
        return parsed.invoices


class OpenAIExtractor:
    def __init__(self) -> None:
        import openai

        settings = get_settings()
        self.model = settings.openai_model
        self.reasoning_effort = settings.openai_reasoning_effort
        self.name = f"openai:{self.model}"
        self.client = openai.OpenAI(api_key=settings.openai_api_key or None, max_retries=4)

    def extract(self, text: str, images: list[bytes] | None = None) -> list[InvoiceExtraction]:
        content: list[dict] = []
        # Low-confidence OCR pages are also sent as images so the model can read them directly.
        for png in (images or [])[:5]:
            data = base64.standard_b64encode(png).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}})
        content.append({"type": "text", "text": f"<document>\n{text}\n</document>\n\nExtract every invoice in this document."})

        kwargs: dict = {}
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort
        completion = self.client.chat.completions.parse(
            model=self.model,
            max_completion_tokens=16000,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}],
            response_format=ExtractionBatch,  # SDK turns the Pydantic model into a strict JSON schema
            **kwargs,
        )
        choice = completion.choices[0]
        if choice.message.refusal:
            raise RuntimeError(f"Model declined to extract: {choice.message.refusal}")
        if choice.finish_reason == "length":
            raise RuntimeError("Extraction output truncated (max_completion_tokens); segment is too large")
        parsed = choice.message.parsed
        if parsed is None:
            raise RuntimeError("Model returned no parseable output")
        return parsed.invoices


# ---------------- Heuristic fallback ----------------

# Currency prefix: an ISO code, "Tk", a symbol, or 2-3 OCR-garbled letters ("Th 5,185.44"); parse_amount drops it.
_AMOUNT = r"[-(]?(?:[A-Za-z]{2,3}\.?\s?|[$€£৳₹]\s?)?\d[\d,]*(?:\.\d{1,2})?\)?"
_NUM = r"[-(]?(?:[$€£৳₹]\s?)?\d[\d,]*(?:\.\d{1,2})?\)?"
_SEP = r"[\s:;,]*"  # label and value may be on the same or next line; OCR adds stray punctuation
_PATTERNS = {
    "invoice_number": re.compile(r"invoice\s*(?:no\.?|number|#)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{2,30})", re.I),
    "invoice_date": re.compile(
        r"(?:invoice\s*)?date" + _SEP
        + r"(\d{1,4}[\-/. ][0-9A-Za-z]{1,9}[\-/. ,]+\d{2,4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})",
        re.I,
    ),
    "supplier_name": re.compile(r"(?:from|supplier|vendor|seller)\s*:\s*(.+)", re.I),
    "customer_name": re.compile(r"(?:bill(?:ed)?\s*to|customer|client|sold\s*to)\s*:\s*(.+)", re.I),
    "subtotal": re.compile(rf"sub\s*-?\s*total{_SEP}({_AMOUNT})", re.I),
    "tax": re.compile(rf"(?:tax|vat|gst)(?:\s*\([^)]*\))?{_SEP}({_AMOUNT})", re.I),
    "total": re.compile(rf"(?<!sub)(?<!sub )(?:grand\s*)?total(?:\s*due|\s*amount)?{_SEP}({_AMOUNT})", re.I),
    "currency": re.compile(r"\b(USD|EUR|GBP|BDT|INR)\b|([$€£৳₹])"),
}
_CURRENCY_LABEL = re.compile(r"currency\s*[:;]?\s*([A-Za-z0-9]{3})\b", re.I)
_KNOWN_CODES = ("USD", "EUR", "GBP", "BDT", "INR", "JPY", "CNY", "AUD", "CAD", "SGD", "AED", "SAR")
_TITLE = re.compile(r"^(?:(?:tax\s+)?invoice|receipt|bill)\s+|\s+(?:(?:tax\s+)?invoice|receipt|bill)$", re.I)

# OCR confuses visually similar glyphs (D/O/0, l/1/t/!, rn/m). Comparing labels after mapping each glyph to its
# class lets "Subtotat", "Oate", "Cunency", "Bilt To" match their labels without loosening the value patterns.
_GLYPH_CLASS = str.maketrans({"0": "o", "q": "o", "d": "o", "1": "l", "i": "l", "t": "l", "!": "l", "|": "l",
                              "f": "l", "r": "n", "m": "n", "5": "s"})
_LABELS = {"subtotal": "Subtotal", "total": "Total", "tax": "Tax", "date": "Date", "currency": "Currency",
           "billto": "Bill To"}
_LABEL_PREFIX = re.compile(r"^(\W*)([A-Za-z0-9!|]+(?: [A-Za-z0-9!|]{2})?)(?=\s*[:;])")


def _glyphs(s: str) -> str:
    return re.sub(r"[^a-z0-9!|]", "", s.lower()).translate(_GLYPH_CLASS)


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _fix_ocr_labels(text: str) -> str:
    """Restore OCR-garbled field labels at the start of 'Label: value' lines. Values are never touched."""
    out = []
    for line in text.splitlines():
        m = _LABEL_PREFIX.match(line)
        if m:
            seen = _glyphs(m.group(2))
            best, dist = None, 99
            for key, label in _LABELS.items():
                d = _edit_distance(seen, _glyphs(key))
                if d < dist:
                    best, dist = label, d
            # Short labels must match exactly after glyph mapping; long ones may differ by one glyph.
            allowed = 1 if len(seen) >= 6 else 0
            if best and dist <= allowed and m.group(2) != best:
                line = m.group(1) + best + line[m.end(2):]
        out.append(line)
    return "\n".join(out)


def _snap_currency(raw: str) -> str | None:
    """'BOT' -> 'BDT', 'USO' -> 'USD': nearest known ISO code by glyph class; None if ambiguous or unknown."""
    if raw.upper() in _KNOWN_CODES:
        return raw.upper()
    hits = [c for c in _KNOWN_CODES if _glyphs(c) == _glyphs(raw)]
    return hits[0] if len(hits) == 1 else None
_LINE = re.compile(rf"^\s*(?P<desc>[A-Za-z][\w &'()\-./]{{2,60}}?)\s+(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>{_NUM})\s+(?P<amt>{_NUM})\s*$")
_IS_NUM = re.compile(rf"^\s*{_NUM}\s*$")
_SKIP = re.compile(r"total|tax|vat|qty|amount|price|description", re.I)


def _amount_str(raw: str) -> str | None:
    try:
        v = parse_amount(raw)
    except ValueError:
        return None
    return str(v) if v is not None else None


def _line_items(text: str) -> list[dict]:
    """Rows on one line ("Chair 2 10.00 20.00", typical of OCR) or one cell per line (PDF text layers)."""
    rows = [ln.strip() for ln in text.splitlines() if ln.strip()]
    items, i = [], 0
    while i < len(rows):
        m = _LINE.match(rows[i])
        if m and not _SKIP.search(m.group("desc")):
            items.append({"description": m.group("desc").strip(), "quantity": m.group("qty"),
                          "unit_price": _amount_str(m.group("unit")), "amount": _amount_str(m.group("amt"))})
            i += 1
            continue
        window = rows[i : i + 4]
        if (len(window) == 4 and re.search(r"[A-Za-z]", window[0]) and not _SKIP.search(window[0])
                and all(_IS_NUM.match(c) for c in window[1:])):
            items.append({"description": window[0], "quantity": window[1],
                          "unit_price": _amount_str(window[2]), "amount": _amount_str(window[3])})
            i += 4
            continue
        i += 1
    return items


class HeuristicExtractor:
    """Regex baseline. Values come only from matched text; anything unmatched stays null."""

    name = "heuristic:regex"

    def extract(self, text: str, images: list[bytes] | None = None) -> list[InvoiceExtraction]:
        text = _fix_ocr_labels(text)
        found: dict[str, str | None] = {}
        evidence = []
        for field, pat in _PATTERNS.items():
            matches = list(pat.finditer(text))
            if not matches:
                found[field] = None
                continue
            m = matches[-1] if field == "total" else matches[0]  # grand total is usually last
            value = next((g for g in m.groups() if g), m.group(0)).strip()
            if field in ("subtotal", "tax", "total"):
                value = _amount_str(value)
            found[field] = value
            evidence.append({"field": field, "source_text": m.group(0)[:200], "confidence": "medium"})

        if not found.get("invoice_number") and not found.get("total"):
            return []

        # An explicit "Currency:" label beats a stray symbol elsewhere on the page.
        if (m := _CURRENCY_LABEL.search(text)) and (code := _snap_currency(m.group(1))):
            found["currency"] = code
            evidence.append({"field": "currency", "source_text": m.group(0),
                             "confidence": "medium" if code == m.group(1).upper() else "low"})

        if found["supplier_name"] is None:
            # Unlabelled letterhead: the first line that isn't a title is usually the issuer.
            first = next((ln.strip() for ln in text.splitlines()
                          if ln.strip() and not re.fullmatch(r"\[page \d+\]|(tax\s+)?invoice|receipt", ln.strip(), re.I)), None)
            if first:
                first = _TITLE.sub("", first).strip()  # OCR merges a right-aligned "INVOICE" title into the line
            if first and re.search(r"[A-Za-z]{3}", first) and len(first) <= 80:
                found["supplier_name"] = first
                evidence.append({"field": "supplier_name", "source_text": first, "confidence": "low"})

        return [
            InvoiceExtraction.model_validate(
                {**found, "line_items": _line_items(text), "evidence": evidence, "notes": "heuristic extraction"}
            )
        ]


def get_extractor() -> Extractor:
    settings = get_settings()
    llm = {"anthropic": AnthropicExtractor, "openai": OpenAIExtractor}.get(settings.llm_provider)
    if llm is not None:
        try:
            return llm()
        except Exception as e:  # missing key / SDK problem: degrade rather than fail every job
            log.warning("%s extractor unavailable (%s); using heuristic extractor", settings.llm_provider, e)
    return HeuristicExtractor()

"""Split a long document (e.g. a 1000-page PDF batch) into invoice-sized segments.

Heuristic: a page that carries an invoice number different from the current segment's starts a
new segment; pages with no number (continuations, T&Cs) attach to the current segment.
Segments are also capped in size so each LLM call stays small and parallelizable.
"""

import re
from dataclasses import dataclass

from app.pipeline.types import PageText

INVOICE_NO_RE = re.compile(
    r"(?:invoice|inv|bill)\s*(?:no\.?|number|num|#|id)?\s*[:#.\-]?\s*([A-Z0-9][A-Z0-9\-/_.]{2,30})",
    re.IGNORECASE,
)
PAGE_ONE_RE = re.compile(r"\bpage\s*1\s*(?:of|/)\s*\d+", re.IGNORECASE)
# Words that follow "invoice" but are not numbers.
_STOP = {"date", "total", "to", "from", "amount", "number", "details", "summary", "no", "due"}


@dataclass
class Segment:
    page_start: int
    page_end: int
    text: str
    pages: list[PageText]

    @property
    def source_ref(self) -> str:
        if self.page_start == self.page_end:
            return f"page {self.page_start}"
        return f"pages {self.page_start}-{self.page_end}"


def find_invoice_number(text: str) -> str | None:
    head = text[:1500]  # invoice numbers live near the top of a page
    for m in INVOICE_NO_RE.finditer(head):
        cand = m.group(1).strip(".-/")
        if cand.lower() in _STOP or not any(ch.isdigit() for ch in cand):
            continue
        return cand.upper()
    return None


def segment_pages(pages: list[PageText], max_chars: int = 60_000) -> list[Segment]:
    segments: list[Segment] = []
    current: list[PageText] = []
    current_no: str | None = None

    def flush() -> None:
        if current:
            segments.append(
                Segment(
                    page_start=current[0].page_number,
                    page_end=current[-1].page_number,
                    text="\n\n".join(f"[page {p.page_number}]\n{p.text}" for p in current),
                    pages=list(current),
                )
            )

    for page in pages:
        if not page.text.strip() and not page.image_png:
            continue
        no = find_invoice_number(page.text)
        starts_new = bool(current) and (
            (no is not None and current_no is not None and no != current_no)
            or (PAGE_ONE_RE.search(page.text[:2000]) is not None)
        )
        too_big = bool(current) and sum(len(p.text) for p in current) + len(page.text) > max_chars
        if starts_new or too_big:
            flush()
            current, current_no = [], None
        current.append(page)
        current_no = current_no or no
    flush()
    return segments

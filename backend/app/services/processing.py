"""End-to-end processing of one document. Runs inside an RQ worker (or inline in tests).

ingest -> segment -> extract (parallel per segment) -> normalize -> validate -> persist -> index
Every stage writes a ProcessingEvent with its duration, so the UI can show history and timings.
"""

import logging
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, DocStatus, Document, Invoice, Page, ProcessingEvent, Severity, ValidationIssue
from app.pipeline.embed import chunk_text, get_embedder
from app.pipeline.extract import Extractor, get_extractor
from app.pipeline.normalize import NormalizedInvoice, normalize
from app.pipeline.ocr import ingest_image
from app.pipeline.pdf import ingest_pdf
from app.pipeline.segment import Segment, segment_pages
from app.pipeline.spreadsheet import ingest_spreadsheet
from app.pipeline.types import IngestResult
from app.pipeline.validate import Issue, dedupe_key, needs_review, validate

log = logging.getLogger(__name__)

# Progress budget per stage (fractions of the bar).
P_INGEST, P_EXTRACT, P_FINAL = 0.45, 0.90, 1.0


class Tracker:
    def __init__(self, db: Session, doc: Document) -> None:
        self.db, self.doc = db, doc
        self._last_commit = 0.0

    def progress(self, value: float) -> None:
        self.doc.progress = round(min(max(value, 0.0), 1.0), 3)
        if time.monotonic() - self._last_commit > 1.0:  # throttle writes
            self.db.commit()
            self._last_commit = time.monotonic()

    @contextmanager
    def stage(self, name: str):
        start = time.perf_counter()
        try:
            yield
        except Exception as e:
            self.event(name, "error", str(e), start)
            raise
        self.event(name, "ok", None, start)

    def event(self, stage: str, status: str, message: str | None, start: float | None = None) -> None:
        ms = int((time.perf_counter() - start) * 1000) if start else None
        self.db.add(ProcessingEvent(document_id=self.doc.id, stage=stage, status=status, message=message, duration_ms=ms))
        self.db.commit()


def ingest(doc: Document, data: bytes, progress) -> IngestResult:
    if doc.file_type == "pdf":
        pages, warnings = ingest_pdf(data, progress)
        return IngestResult(pages=pages, warnings=warnings)
    if doc.file_type == "image":
        return IngestResult(pages=ingest_image(data, progress))
    pages, records, warnings = ingest_spreadsheet(data, doc.file_type)
    return IngestResult(pages=pages, records=records, warnings=warnings)


def _extract_segment(extractor: Extractor, seg: Segment) -> list[tuple[Segment, NormalizedInvoice, dict]]:
    images = [p.image_png for p in seg.pages if p.image_png]
    results = []
    for ext in extractor.extract(seg.text, images=images or None):
        raw = ext.model_dump()
        evidence = {e["field"]: e["confidence"] for e in raw.get("evidence", [])}
        results.append((seg, normalize(raw, seg.text, evidence), raw))
    return results


@dataclass
class Extracted:
    invoice: NormalizedInvoice
    raw: dict
    extractor: str
    source_ref: str | None
    page_start: int | None
    page_end: int | None


def extract_invoices(
    result: IngestResult, extractor: Extractor, max_chars: int = 60_000, progress=lambda _f: None
) -> list[Extracted]:
    """Pure (DB-free) extraction step, shared by the worker and the evaluation harness."""
    out: list[Extracted] = []
    # Spreadsheet ledgers: rows are already structured, no LLM call needed.
    if result.records:
        for rec in result.records:
            source = " ".join(str(v) for v in rec.fields.values() if v is not None)
            source += " " + " ".join(str(v) for li in rec.line_items for v in li.values() if v is not None)
            inv = normalize({**rec.fields, "line_items": rec.line_items}, source, {})
            out.append(Extracted(inv, {"fields": rec.fields, "line_items": rec.line_items}, "spreadsheet:columns",
                                 rec.source_ref, rec.page_number, rec.page_number))
        progress(1.0)
        return out

    segments = segment_pages(result.pages, max_chars)
    done = 0
    # LLM calls are I/O bound: run segments concurrently; results keep segment order.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for seg_results in pool.map(lambda s: _extract_segment(extractor, s), segments):
            for seg, inv, raw in seg_results:
                out.append(Extracted(inv, raw, extractor.name, seg.source_ref, seg.page_start, seg.page_end))
            done += 1
            progress(done / max(len(segments), 1))
    return out


LEDGER_TYPES = ("xlsx", "xls", "csv")


def _find_duplicates(db: Session, key: str | None, exclude: set[uuid.UUID], file_type: str) -> list[str]:
    """Same supplier + invoice number already stored in a source of the same kind.

    A PDF invoice and its row in an Excel ledger are the same invoice recorded twice on purpose
    (that is what /reconcile compares), so documents are only compared with documents and
    ledgers with ledgers.
    """
    if not key:
        return []
    same_kind = (
        Document.file_type.in_(LEDGER_TYPES) if file_type in LEDGER_TYPES else Document.file_type.notin_(LEDGER_TYPES)
    )
    stmt = (
        select(Invoice.id, Document.filename, Invoice.source_ref)
        .join(Document)
        .where(Invoice.dedupe_key == key, same_kind)
    )
    if exclude:
        stmt = stmt.where(Invoice.id.notin_(exclude))
    rows = db.execute(stmt).all()
    return [f"{fn} ({ref or 'document'})" for _id, fn, ref in rows]


def persist_invoice(
    db: Session, doc: Document, inv: NormalizedInvoice, raw: dict, extractor: str,
    source_ref: str | None, page_start: int | None, page_end: int | None,
) -> Invoice:
    key = dedupe_key(inv)
    # Earlier invoices of this same document are already flushed, so in-document repeats are caught too.
    dupes = _find_duplicates(db, key, set(), doc.file_type)
    issues = validate(inv, duplicate_of=dupes)
    row = Invoice(
        document_id=doc.id,
        source_ref=source_ref,
        page_start=page_start,
        page_end=page_end,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        line_items=inv.line_items,
        field_confidence=inv.field_confidence,
        raw_extraction=raw,
        extractor=extractor,
        dedupe_key=key,
        needs_review=needs_review(issues),
    )
    row.issues = [ValidationIssue(code=i.code, severity=Severity(i.severity), field=i.field, message=i.message) for i in issues]
    db.add(row)
    db.flush()
    return row


def _reset(db: Session, doc: Document) -> None:
    db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
    db.execute(delete(Invoice).where(Invoice.document_id == doc.id))
    db.execute(delete(Page).where(Page.document_id == doc.id))
    doc.error, doc.progress, doc.text = None, 0.0, None
    db.commit()


def process_document(document_id: str) -> str:
    settings = get_settings()
    db = SessionLocal()
    try:
        doc = db.get(Document, uuid.UUID(str(document_id)))
        if doc is None:
            return "missing"
        _reset(db, doc)
        doc.status = DocStatus.processing
        doc.attempts += 1
        db.commit()
        t = Tracker(db, doc)
        t.event("pipeline", "started", f"attempt {doc.attempts}")

        try:
            data = Path(doc.storage_path).read_bytes()

            with t.stage("ingest"):
                result = ingest(doc, data, lambda f: t.progress(f * P_INGEST))
                doc.page_count = result.page_count
                doc.text = result.full_text
                db.add_all(
                    Page(document_id=doc.id, page_number=p.page_number, label=p.label, method=p.method,
                         ocr_confidence=p.ocr_confidence, text=p.text)
                    for p in result.pages
                )
                for w in result.warnings:
                    t.event("ingest", "warning", w)
                db.commit()

            extractor = get_extractor()

            with t.stage("extract"):
                extracted = extract_invoices(
                    result, extractor, settings.llm_max_chars_per_call,
                    lambda f: t.progress(P_INGEST + (P_EXTRACT - P_INGEST) * f),
                )
                invoices = [
                    persist_invoice(db, doc, e.invoice, e.raw, e.extractor, e.source_ref, e.page_start, e.page_end)
                    for e in extracted
                ]
                db.commit()

            with t.stage("index"):
                index_document(db, doc, result, invoices)

            doc.status = DocStatus.needs_review if (not invoices or any(i.needs_review for i in invoices)) else DocStatus.completed
            if not invoices:
                t.event("extract", "warning", "No invoice found in document")
            doc.progress = P_FINAL
            db.commit()
            t.event("pipeline", "ok", f"{len(invoices)} invoice(s)")
            return doc.status.value

        except Exception as e:
            db.rollback()
            log.exception("processing failed for %s", document_id)
            doc = db.get(Document, uuid.UUID(str(document_id)))
            doc.status = DocStatus.failed
            doc.error = f"{type(e).__name__}: {e}"
            db.commit()
            db.add(ProcessingEvent(document_id=doc.id, stage="pipeline", status="error",
                                   message=traceback.format_exc(limit=3)))
            db.commit()
            return "failed"
    finally:
        db.close()


def index_document(db: Session, doc: Document, result: IngestResult, invoices: list[Invoice]) -> None:
    texts: list[tuple[int | None, uuid.UUID | None, str]] = []
    for inv in invoices:
        summary = (
            f"Invoice {inv.invoice_number or '?'} from {inv.supplier_name or '?'} to {inv.customer_name or '?'} "
            f"dated {inv.invoice_date or '?'} total {inv.total or '?'} {inv.currency or ''}. "
            + "; ".join(str(li.get("description")) for li in inv.line_items if li.get("description"))
        )
        texts.append((inv.page_start, inv.id, summary))
    for p in result.pages:
        for c in chunk_text(p.text):
            texts.append((p.page_number, None, c))
    if not texts:
        return
    vectors = get_embedder().embed([t for _, _, t in texts])
    db.add_all(
        Chunk(document_id=doc.id, invoice_id=inv_id, page_number=page, content=content, embedding=vec)
        for (page, inv_id, content), vec in zip(texts, vectors)
    )
    db.commit()

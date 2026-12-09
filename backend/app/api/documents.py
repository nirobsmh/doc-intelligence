import hashlib
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db import get_db
from app.models import DocStatus, Document, Invoice, ValidationIssue
from app.pipeline.detect import MIME, detect_file_type
from app.pipeline.types import UnsupportedFileError
from app.schemas import (
    DocumentDetail,
    DocumentSummary,
    EventOut,
    InvoiceOut,
    InvoicePatch,
    ReconcileRequest,
    ReconcileResult,
)
from app.services.corrections import apply_correction
from app.services.reconcile import reconcile
from app.worker import enqueue_document

router = APIRouter(tags=["documents"])

MAX_FILES_PER_REQUEST = 50


def _summary(doc: Document, invoice_count: int = 0, issue_count: int = 0) -> DocumentSummary:
    s = DocumentSummary.model_validate(doc)
    s.invoice_count, s.issue_count = invoice_count, issue_count
    return s


@router.post("/documents", response_model=list[DocumentSummary], status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    """Upload one or more files. Each is validated, stored, and queued for background processing."""
    settings = get_settings()
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(400, f"At most {MAX_FILES_PER_REQUEST} files per request")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    created: list[Document] = []
    rejected: list[str] = []
    for f in files:
        data = await f.read(max_bytes + 1)
        name = (f.filename or "upload").replace("/", "_").replace("\\", "_")[:255]
        if len(data) > max_bytes:
            rejected.append(f"{name}: larger than {settings.max_upload_mb} MB")
            continue
        if not data:
            rejected.append(f"{name}: empty file")
            continue
        try:
            kind = detect_file_type(name, data[:16])
        except UnsupportedFileError as e:
            rejected.append(f"{name}: {e}")
            continue

        doc_id = uuid.uuid4()
        # Stored under a server-generated name; the client filename is never used as a path.
        path = settings.storage_dir / f"{doc_id}{_ext(name)}"
        path.write_bytes(data)
        doc = Document(
            id=doc_id, filename=name, file_type=kind, mime_type=MIME[kind], size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(), storage_path=str(path.resolve()), status=DocStatus.queued, meta={},
        )
        db.add(doc)
        created.append(doc)
    db.commit()

    if rejected and not created:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, {"rejected": rejected})
    for doc in created:
        enqueue_document(str(doc.id))
    for doc in created:
        db.refresh(doc)
    return [_summary(d) for d in created]


def _ext(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot != -1 else ""


@router.get("/documents", response_model=list[DocumentSummary])
def list_documents(
    status_: DocStatus | None = Query(None, alias="status"),
    q: str | None = Query(None, description="Filename / supplier / invoice number contains"),
    supplier: str | None = None,
    invoice_number: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_total: Decimal | None = None,
    max_total: Decimal | None = None,
    needs_review: bool | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """Keyword filtering over document metadata and extracted invoice fields."""
    stmt = select(Document)
    inv_filters = []
    if supplier:
        inv_filters.append(Invoice.supplier_name.ilike(f"%{supplier}%"))
    if invoice_number:
        inv_filters.append(Invoice.invoice_number.ilike(f"%{invoice_number}%"))
    if date_from:
        inv_filters.append(Invoice.invoice_date >= date_from)
    if date_to:
        inv_filters.append(Invoice.invoice_date <= date_to)
    if min_total is not None:
        inv_filters.append(Invoice.total >= min_total)
    if max_total is not None:
        inv_filters.append(Invoice.total <= max_total)
    if needs_review is not None:
        inv_filters.append(Invoice.needs_review == needs_review)
    if inv_filters:
        stmt = stmt.where(Document.id.in_(select(Invoice.document_id).where(*inv_filters)))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(
                Document.filename.ilike(like),
                Document.id.in_(
                    select(Invoice.document_id).where(or_(Invoice.supplier_name.ilike(like), Invoice.invoice_number.ilike(like)))
                ),
            )
        )
    if status_:
        stmt = stmt.where(Document.status == status_)
    docs = db.scalars(stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)).all()

    ids = [d.id for d in docs]
    inv_counts = dict(
        db.execute(select(Invoice.document_id, func.count()).where(Invoice.document_id.in_(ids)).group_by(Invoice.document_id)).all()
    ) if ids else {}
    issue_counts = dict(
        db.execute(
            select(Invoice.document_id, func.count(ValidationIssue.id))
            .join(ValidationIssue)
            .where(Invoice.document_id.in_(ids))
            .group_by(Invoice.document_id)
        ).all()
    ) if ids else {}
    return [_summary(d, inv_counts.get(d.id, 0), issue_counts.get(d.id, 0)) for d in docs]


def _get_doc(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.scalar(
        select(Document)
        .where(Document.id == document_id)
        .options(
            selectinload(Document.invoices).selectinload(Invoice.issues),
            selectinload(Document.invoices).selectinload(Invoice.corrections),
            selectinload(Document.events),
            selectinload(Document.pages),
        )
    )
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, include_text: bool = False, db: Session = Depends(get_db)):
    """Document metadata, extracted invoices with validation issues, and processing history."""
    doc = _get_doc(db, document_id)
    detail = DocumentDetail(
        **DocumentSummary.model_validate(doc).model_dump(),
        events=[EventOut.model_validate(e) for e in doc.events],
    )
    detail.invoice_count = len(doc.invoices)
    detail.issue_count = sum(len(i.issues) for i in doc.invoices)
    detail.invoices = [InvoiceOut.model_validate(i) for i in sorted(doc.invoices, key=lambda i: (i.page_start or 0, i.source_ref or ""))]
    detail.pages = [
        {"page_number": p.page_number, "label": p.label, "method": p.method, "ocr_confidence": p.ocr_confidence,
         **({"text": p.text} if include_text else {"chars": len(p.text)})}
        for p in doc.pages
    ]
    return detail


@router.get("/documents/{document_id}/status")
def get_status(document_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return {"id": doc.id, "status": doc.status, "progress": doc.progress, "error": doc.error, "attempts": doc.attempts}


@router.get("/documents/{document_id}/file")
def download_file(document_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    # inline so PDFs/images render in the review UI's preview pane
    return FileResponse(doc.storage_path, filename=doc.filename, content_disposition_type="inline",
                        media_type=doc.mime_type if doc.file_type != "image" else None)


@router.get("/documents/{document_id}/results")
def get_results(document_id: uuid.UUID, db: Session = Depends(get_db)):
    """Structured extraction results as plain JSON (for downstream systems)."""
    doc = _get_doc(db, document_id)
    return {
        "document_id": doc.id,
        "filename": doc.filename,
        "status": doc.status,
        "invoices": [
            InvoiceOut.model_validate(i).model_dump(mode="json", exclude={"corrections"}) for i in doc.invoices
        ],
    }


@router.post("/documents/{document_id}/reprocess", response_model=DocumentSummary, status_code=202)
def reprocess(document_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    if doc.status == DocStatus.processing:
        raise HTTPException(409, "Document is already processing")
    doc.status, doc.progress, doc.error = DocStatus.queued, 0.0, None
    db.commit()
    enqueue_document(str(doc.id))
    db.refresh(doc)
    return _summary(doc)


@router.post("/jobs/reprocess-failed")
def reprocess_failed(db: Session = Depends(get_db)):
    """Re-queue every failed document."""
    docs = db.scalars(select(Document).where(Document.status == DocStatus.failed)).all()
    for d in docs:
        d.status, d.progress, d.error = DocStatus.queued, 0.0, None
    db.commit()
    for d in docs:
        enqueue_document(str(d.id))
    return {"requeued": [str(d.id) for d in docs]}


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut)
def correct_invoice(invoice_id: uuid.UUID, patch: InvoicePatch, db: Session = Depends(get_db)):
    """Manual correction: records an audit entry per changed field and re-runs validation."""
    inv = db.scalar(
        select(Invoice).where(Invoice.id == invoice_id).options(selectinload(Invoice.issues), selectinload(Invoice.corrections))
    )
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    return InvoiceOut.model_validate(apply_correction(db, inv, patch))


@router.post("/reconcile", response_model=ReconcileResult)
def reconcile_documents(req: ReconcileRequest, db: Session = Depends(get_db)):
    """Cross-verify the invoices of two documents (e.g. a PDF batch against an Excel ledger)."""
    left = db.scalars(select(Invoice).where(Invoice.document_id == req.left_document_id)).all()
    right = db.scalars(select(Invoice).where(Invoice.document_id == req.right_document_id)).all()
    if not left and not right:
        raise HTTPException(404, "Neither document has extracted invoices")
    return reconcile(list(left), list(right))

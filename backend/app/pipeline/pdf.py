"""PDF ingestion: native text where available, OCR for scanned pages.

Each page is classified independently, so mixed PDFs (digital pages + scanned attachments) work.
Scanned pages are OCR'd in a thread pool (Tesseract runs as a subprocess, so threads parallelize).
"""

from concurrent.futures import ThreadPoolExecutor, as_completed

import pymupdf as fitz
from PIL import Image

from app.config import get_settings
from app.pipeline.ocr import _png_bytes, ocr_image
from app.pipeline.types import CorruptFileError, PageText, ProgressFn, noop_progress

OCR_DPI = 300


def _open(data: bytes) -> fitz.Document:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:  # PyMuPDF raises several types for broken files
        raise CorruptFileError(f"Cannot open PDF: {e}") from e
    if doc.needs_pass:
        raise CorruptFileError("PDF is password-protected")
    if doc.page_count == 0:
        raise CorruptFileError("PDF has no pages")
    return doc


def _render(doc: fitz.Document, index: int) -> Image.Image:
    pix = doc[index].get_pixmap(dpi=OCR_DPI)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def ingest_pdf(data: bytes, progress: ProgressFn = noop_progress) -> tuple[list[PageText], list[str]]:
    settings = get_settings()
    doc = _open(data)
    warnings: list[str] = []
    if doc.page_count > settings.max_pdf_pages:
        raise CorruptFileError(f"PDF has {doc.page_count} pages; limit is {settings.max_pdf_pages}")

    total = doc.page_count
    pages: dict[int, PageText] = {}
    scanned: list[int] = []

    for i in range(total):
        try:
            text = doc[i].get_text("text") or ""
        except Exception as e:
            warnings.append(f"Page {i + 1}: text layer unreadable ({e}); falling back to OCR")
            text = ""
        if len(text.strip()) >= settings.min_text_chars_per_page:
            pages[i] = PageText(page_number=i + 1, text=text, method="pdf_text")
        else:
            scanned.append(i)
    done = len(pages)
    progress(done / total)

    if scanned:
        # Render in the main thread (PyMuPDF documents are not thread-safe), OCR in the pool.
        def work(index: int, img: Image.Image) -> PageText:
            res = ocr_image(img)
            low = res.confidence < settings.ocr_min_confidence
            return PageText(
                page_number=index + 1,
                text=res.text,
                method="ocr",
                ocr_confidence=round(res.confidence, 1),
                image_png=_png_bytes(img) if low else None,
            )

        with ThreadPoolExecutor(max_workers=settings.ocr_workers) as pool:
            futures = {}
            for i in scanned:
                try:
                    futures[pool.submit(work, i, _render(doc, i))] = i
                except Exception as e:
                    warnings.append(f"Page {i + 1}: could not render ({e})")
                    pages[i] = PageText(page_number=i + 1, text="", method="ocr", ocr_confidence=0.0)
            for fut in as_completed(futures):
                i = futures[fut]
                try:
                    pages[i] = fut.result()
                except Exception as e:
                    warnings.append(f"Page {i + 1}: OCR failed ({e})")
                    pages[i] = PageText(page_number=i + 1, text="", method="ocr", ocr_confidence=0.0)
                done += 1
                progress(done / total)

    doc.close()
    return [pages[i] for i in sorted(pages)], warnings

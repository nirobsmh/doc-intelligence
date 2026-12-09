"""Document processing: type detection, digital PDFs, OCR, spreadsheets, corrupted files."""

import pytest

from app.pipeline.detect import detect_file_type
from app.pipeline.ocr import ingest_image
from app.pipeline.pdf import ingest_pdf
from app.pipeline.segment import find_invoice_number, segment_pages
from app.pipeline.spreadsheet import ingest_spreadsheet, map_columns
from app.pipeline.types import CorruptFileError, PageText, UnsupportedFileError
from eval import synth
from tests.conftest import requires_tesseract

# ---------- detection ----------


def test_detects_types_from_magic_bytes(digital_pdf):
    assert detect_file_type("a.pdf", digital_pdf[:16]) == "pdf"
    assert detect_file_type("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 8) == "image"
    assert detect_file_type("a.TIFF", b"II*\x00" + b"0" * 12) == "image"
    assert detect_file_type("a.xlsx", b"PK\x03\x04" + b"0" * 12) == "xlsx"
    assert detect_file_type("a.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 8) == "xls"
    assert detect_file_type("a.csv", b"a,b,c\n1,2,3\n") == "csv"


@pytest.mark.parametrize(
    "name,head",
    [
        ("evil.exe", b"MZ\x90\x00"),  # extension not allowed
        ("fake.pdf", b"\x89PNG\r\n\x1a\n" + b"0" * 8),  # extension lies about content
        ("garbage.pdf", b"\x00\x01\x02\x03" * 4),  # unknown content
        ("binary.csv", b"\x00\x00\x00binary"),
    ],
)
def test_rejects_bad_files(name, head):
    with pytest.raises(UnsupportedFileError):
        detect_file_type(name, head)


# ---------- PDF ----------


def test_digital_pdf_uses_text_layer(digital_pdf, invoice):
    pages, warnings = ingest_pdf(digital_pdf)
    assert len(pages) == 1 and pages[0].method == "pdf_text"
    assert invoice.invoice_number in pages[0].text
    assert warnings == []


def test_multi_page_pdf_keeps_page_order(rng):
    invs = [synth.make_invoice(rng, i) for i in range(1, 6)]
    pages, _ = ingest_pdf(synth.pdf_bytes(invs))
    assert [p.page_number for p in pages] == [1, 2, 3, 4, 5]
    assert all(inv.invoice_number in p.text for inv, p in zip(invs, pages))


@pytest.mark.parametrize("data", [b"%PDF-1.7\n garbage", b"%PDF"])
def test_corrupted_pdf_raises(data):
    with pytest.raises(CorruptFileError):
        ingest_pdf(data)


def test_truncated_pdf_raises_or_recovers(digital_pdf):
    """PyMuPDF can sometimes repair truncated files; either outcome is fine, crashing is not."""
    try:
        pages, _ = ingest_pdf(digital_pdf[: len(digital_pdf) // 3])
    except CorruptFileError:
        return
    assert isinstance(pages, list)


@requires_tesseract
def test_scanned_pdf_falls_back_to_ocr(digital_pdf, invoice, rng):
    img = synth.degrade(synth.rasterize(digital_pdf)[0], rng, "good")
    pages, _ = ingest_pdf(synth.scanned_pdf_bytes([img]))
    assert pages[0].method == "ocr"
    assert pages[0].ocr_confidence is not None and pages[0].ocr_confidence > 50
    assert invoice.invoice_number.replace("-", "") in pages[0].text.replace("-", "").replace(" ", "")


# ---------- OCR on images ----------


@requires_tesseract
def test_ocr_poor_quality_photo_still_reads_total(digital_pdf, invoice, rng):
    img = synth.degrade(synth.rasterize(digital_pdf)[0], rng, "poor")
    pages = ingest_image(synth.image_bytes(img, "JPEG"))
    assert pages[0].method == "ocr"
    digits = "".join(ch for ch in pages[0].text if ch.isdigit())
    assert invoice.total.replace(".", "") in digits


@requires_tesseract
def test_multi_frame_tiff_becomes_pages(digital_pdf, rng):
    import io

    frames = [synth.rasterize(digital_pdf)[0].convert("L")] * 2
    buf = io.BytesIO()
    frames[0].save(buf, format="TIFF", save_all=True, append_images=frames[1:])
    pages = ingest_image(buf.getvalue())
    assert [p.page_number for p in pages] == [1, 2]


def test_corrupted_image_raises():
    with pytest.raises(CorruptFileError):
        ingest_image(b"\x89PNG\r\n\x1a\n" + b"not really a png")


# ---------- spreadsheets ----------


def test_xlsx_multiple_sheets_and_title_rows(rng):
    invs = [synth.make_invoice(rng, i) for i in range(1, 6)]
    data = synth.xlsx_bytes({"Q1": invs[:2], "Q2": invs[2:]})
    pages, records, warnings = ingest_spreadsheet(data, "xlsx")
    assert [p.label for p in pages] == ["Q1", "Q2", "Notes"]
    assert sorted(r.fields["invoice_number"] for r in records) == sorted(i.invoice_number for i in invs)
    by_no = {r.fields["invoice_number"]: r for r in records}
    for inv in invs:  # rows sharing an invoice number become its line items
        assert len(by_no[inv.invoice_number].line_items) == len(inv.line_items)
    assert records[0].source_ref.startswith("Q1 row")


def test_csv_semicolon_latin1(rng):
    invs = [synth.make_invoice(rng, i) for i in range(1, 4)]
    pages, records, _ = ingest_spreadsheet(synth.csv_bytes(invs, sep=";", encoding="latin-1"), "csv")
    assert len(records) == 3 and pages[0].method == "csv"


def test_non_ledger_sheet_produces_no_records():
    data = synth.csv_bytes([])  # header only
    _, records, _ = ingest_spreadsheet(b"name,notes\nalice,hello\n", "csv")
    assert records == []
    assert data  # sanity


def test_corrupted_xlsx_raises():
    with pytest.raises(CorruptFileError):
        ingest_spreadsheet(b"PK\x03\x04" + b"\x00" * 200, "xlsx")


def test_header_synonyms():
    m = map_columns(["Inv No", "Bill Date", "Vendor", "Grand Total", "VAT"])
    assert m == {"invoice_number": "Inv No", "invoice_date": "Bill Date", "supplier_name": "Vendor",
                 "total": "Grand Total", "tax": "VAT"}


# ---------- segmentation (large multi-invoice PDFs) ----------


def test_segments_split_on_new_invoice_number():
    pages = [
        PageText(1, "ACME\nInvoice No: INV-001\nitems...", "pdf_text"),
        PageText(2, "continued items, terms and conditions", "pdf_text"),
        PageText(3, "Globex\nInvoice No: INV-002\nitems...", "pdf_text"),
        PageText(4, "", "pdf_text"),  # blank page skipped
        PageText(5, "Invoice #: INV-003 total 5.00", "pdf_text"),
    ]
    segs = segment_pages(pages)
    assert [(s.page_start, s.page_end) for s in segs] == [(1, 2), (3, 3), (5, 5)]


def test_segments_respect_size_cap():
    pages = [PageText(i, "x" * 1000, "pdf_text") for i in range(1, 11)]
    segs = segment_pages(pages, max_chars=3000)
    assert len(segs) >= 4 and all(len(s.text) < 4000 for s in segs)


def test_find_invoice_number_ignores_words():
    assert find_invoice_number("INVOICE\nInvoice Date: 2024-01-01\nInvoice No: AB-1234") == "AB-1234"
    assert find_invoice_number("Invoice total due") is None

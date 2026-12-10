"""Synthetic labeled documents: invoices with known ground truth in every supported format.

Generates digital PDFs, "scanned" PDFs/images (rasterized + rotated + blurred + noise + JPEG),
multi-invoice PDFs, Excel/CSV ledgers, and deliberately broken cases (wrong totals, missing
fields, duplicates, corrupted files) so both extraction accuracy and validation recall can be measured.
"""

import io
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pymupdf as fitz
import numpy as np
from openpyxl import Workbook
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

SUPPLIERS = ["Acme Office Supplies Ltd", "Bengal Tech Solutions", "Northwind Traders", "Meghna Logistics Co",
             "Contoso Hardware Inc", "Padma Printing House", "Globex Medical Supplies", "Sundarban Foods Ltd"]
CUSTOMERS = ["Cottage Home Care", "Dhaka Health Clinic", "Riverside Pharmacy", "Green Valley School",
             "Summit Construction", "Blue Ocean Hotels"]
ITEMS = [("Office chair", 85, 240), ("Printer paper A4 (box)", 12, 30), ("Wireless mouse", 15, 40),
         ("Nursing gloves (100 pcs)", 8, 20), ("Delivery charge", 10, 60), ("Consulting hours", 40, 120),
         ("Toner cartridge", 45, 110), ("Hand sanitizer 5L", 18, 35), ("Monitor 24 inch", 120, 260),
         ("Wheelchair", 150, 400), ("Blood pressure monitor", 30, 90), ("Cleaning service", 50, 200)]
CURRENCIES = [("USD", "$"), ("BDT", "Tk"), ("EUR", "EUR")]
TAX_RATES = [Decimal("0"), Decimal("0.05"), Decimal("0.075"), Decimal("0.10"), Decimal("0.15")]

Q = Decimal("0.01")


@dataclass
class TruthInvoice:
    invoice_number: str
    invoice_date: str
    supplier_name: str
    customer_name: str
    currency: str
    subtotal: str
    tax: str
    total: str
    line_items: list[dict] = field(default_factory=list)
    symbol: str = "$"
    # Error injected on purpose; the validator should flag it (code from validate.py).
    expected_issue: str | None = None


def make_invoice(rng: random.Random, number: int) -> TruthInvoice:
    cur, sym = rng.choice(CURRENCIES)
    lines = []
    for name, lo, hi in rng.sample(ITEMS, rng.randint(2, 6)):
        qty = rng.randint(1, 12)
        unit = (Decimal(rng.randint(lo * 100, hi * 100)) / 100).quantize(Q)
        lines.append({"description": name, "quantity": str(qty), "unit_price": str(unit),
                      "amount": str((unit * qty).quantize(Q))})
    subtotal = sum((Decimal(li["amount"]) for li in lines), Decimal(0)).quantize(Q)
    tax = (subtotal * rng.choice(TAX_RATES)).quantize(Q, rounding=ROUND_HALF_UP)
    d = date(2025, 1, 1) + timedelta(days=rng.randint(0, 600))
    return TruthInvoice(
        invoice_number=f"INV-{d.year}-{number:05d}",
        invoice_date=d.isoformat(),
        supplier_name=rng.choice(SUPPLIERS),
        customer_name=rng.choice(CUSTOMERS),
        currency=cur,
        subtotal=str(subtotal),
        tax=str(tax),
        total=str(subtotal + tax),
        line_items=lines,
        symbol=sym,
    )


def _money(v: str, sym: str) -> str:
    return f"{sym} {Decimal(v):,.2f}"


def draw_invoice(c: canvas.Canvas, inv: TruthInvoice, date_style: int = 0, missing: tuple[str, ...] = ()) -> None:
    w, h = A4
    d = date.fromisoformat(inv.invoice_date)
    date_txt = [d.strftime("%Y-%m-%d"), d.strftime("%d %B %Y"), d.strftime("%B %d, %Y")][date_style % 3]
    y = h - 60
    c.setFont("Helvetica-Bold", 18)
    if "supplier_name" not in missing:
        c.drawString(50, y, inv.supplier_name)
    c.setFont("Helvetica", 10)
    c.drawString(50, y - 16, "House 12, Road 5, Dhanmondi, Dhaka 1205")
    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(w - 50, y, "INVOICE")
    c.setFont("Helvetica", 11)
    if "invoice_number" not in missing:
        c.drawRightString(w - 50, y - 22, f"Invoice No: {inv.invoice_number}")
    c.drawRightString(w - 50, y - 38, f"Date: {date_txt}")
    c.drawString(50, y - 70, f"Bill To: {inv.customer_name}")
    c.drawString(50, y - 86, f"Currency: {inv.currency}")

    y -= 130
    c.setFont("Helvetica-Bold", 10)
    for x, label in ((50, "Description"), (330, "Qty"), (400, "Unit Price"), (490, "Amount")):
        c.drawString(x, y, label)
    c.line(50, y - 4, w - 50, y - 4)
    c.setFont("Helvetica", 10)
    for li in inv.line_items:
        y -= 18
        c.drawString(50, y, li["description"])
        c.drawString(330, y, li["quantity"])
        c.drawString(400, y, f"{Decimal(li['unit_price']):,.2f}")
        c.drawString(490, y, f"{Decimal(li['amount']):,.2f}")
    y -= 30
    c.line(330, y + 12, w - 50, y + 12)
    c.drawString(330, y, "Subtotal:")
    c.drawRightString(w - 50, y, _money(inv.subtotal, inv.symbol))
    c.drawString(330, y - 16, "Tax:")
    c.drawRightString(w - 50, y - 16, _money(inv.tax, inv.symbol))
    c.setFont("Helvetica-Bold", 12)
    if "total" not in missing:
        c.drawString(330, y - 36, "Total:")
        c.drawRightString(w - 50, y - 36, _money(inv.total, inv.symbol))
    c.setFont("Helvetica", 8)
    c.drawString(50, 50, "Payment due within 30 days. Thank you for your business.")


def pdf_bytes(invoices: list[TruthInvoice], date_style: int = 0, missing: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for inv in invoices:
        draw_invoice(c, inv, date_style, missing)
        c.showPage()
    c.save()
    return buf.getvalue()


def degrade(img: Image.Image, rng: random.Random, quality: str) -> Image.Image:
    """Simulate a phone photo / cheap scanner."""
    angle, blur, noise, jpeg = {"good": (0.5, 0.0, 4, 85), "poor": (2.0, 1.0, 14, 45)}[quality]
    img = img.convert("L").rotate(rng.uniform(-angle, angle), expand=True, fillcolor=255)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    arr = np.array(img).astype(np.int16)
    arr += np.random.default_rng(rng.randint(0, 10**6)).normal(0, noise, arr.shape).astype(np.int16)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=jpeg)
    return Image.open(io.BytesIO(buf.getvalue()))


def rasterize(pdf: bytes, dpi: int = 150) -> list[Image.Image]:
    doc = fitz.open(stream=pdf, filetype="pdf")
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    return out


def scanned_pdf_bytes(images: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    rgb = [im.convert("RGB") for im in images]
    rgb[0].save(buf, format="PDF", save_all=True, append_images=rgb[1:], resolution=150)
    return buf.getvalue()


def image_bytes(img: Image.Image, fmt: str) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB" if fmt == "JPEG" else "L").save(buf, format=fmt)
    return buf.getvalue()


LEDGER_HEADERS = ["Invoice No", "Invoice Date", "Supplier", "Customer", "Currency", "Description", "Qty",
                  "Unit Price", "Amount", "Subtotal", "Tax", "Total"]


def ledger_rows(invoices: list[TruthInvoice]) -> list[list]:
    rows = []
    for inv in invoices:
        for li in inv.line_items:
            rows.append([inv.invoice_number, inv.invoice_date, inv.supplier_name, inv.customer_name, inv.currency,
                         li["description"], int(li["quantity"]), float(li["unit_price"]), float(li["amount"]),
                         float(inv.subtotal), float(inv.tax), float(inv.total)])
    return rows


def xlsx_bytes(sheets: dict[str, list[TruthInvoice]], title_rows: int = 2) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, invs in sheets.items():
        ws = wb.create_sheet(name)
        if title_rows:  # real ledgers often start with a title block above the header
            ws.append([f"Purchase ledger - {name}"])
            ws.append([])
        ws.append(LEDGER_HEADERS)
        for r in ledger_rows(invs):
            ws.append(r)
    ws = wb.create_sheet("Notes")  # non-ledger sheet: must not produce invoices
    ws.append(["Prepared by finance team"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_bytes(invoices: list[TruthInvoice], sep: str = ",", encoding: str = "utf-8") -> bytes:
    lines = [sep.join(LEDGER_HEADERS)]
    for r in ledger_rows(invoices):
        lines.append(sep.join(f'"{v}"' if isinstance(v, str) and sep in v else str(v) for v in r))
    return ("\n".join(lines) + "\n").encode(encoding)


def truth_dict(inv: TruthInvoice) -> dict:
    d = asdict(inv)
    d.pop("symbol")
    return d


# ---------------- Unseen layouts (held out from all heuristic tuning) ----------------
# Different wording, positions, date/number formats and distractors than draw_invoice, to test whether an
# extractor generalizes beyond the one layout it was tuned on. Names are disjoint from SUPPLIERS/CUSTOMERS.

ALT_SUPPLIERS = ["Karnaphuli Medical Traders", "Lumen Diagnostics GmbH", "Harborview Office Depot",
                 "Shapla Pharma Distribution", "Brightline IT Services", "Jamuna Linen & Uniforms"]
ALT_CUSTOMERS = ["Sunrise Elder Care", "Mirpur Community Hospital", "Lakeside Nursing Home",
                 "Northgate Dental Clinic", "Old Town Physiotherapy"]
ALT_LAYOUTS = ("modern", "receipt", "letter")


def make_alt_invoice(rng: random.Random, number: int) -> TruthInvoice:
    inv = make_invoice(rng, number)
    inv.supplier_name = rng.choice(ALT_SUPPLIERS)
    inv.customer_name = rng.choice(ALT_CUSTOMERS)
    return inv


def _eu(v: str) -> str:
    """1234.5 -> '1.234,50' (European grouping)."""
    return f"{Decimal(v):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _rate(inv: TruthInvoice) -> str:
    """The printed rate: the TAX_RATES entry the tax was computed from (the tax itself is rounded)."""
    sub, tax = Decimal(inv.subtotal), Decimal(inv.tax)
    rate = min(TAX_RATES, key=lambda r: abs(sub * r - tax)) if sub else Decimal(0)
    return f"{(rate * 100).normalize():f}"


def draw_invoice_alt(c: canvas.Canvas, inv: TruthInvoice, layout: str) -> None:
    w, h = A4
    d = date.fromisoformat(inv.invoice_date)
    sym = {"USD": "US$", "BDT": "Tk.", "EUR": "€"}[inv.currency]

    if layout == "modern":
        # Label/value grid on the right, unlabeled-ish "Prepared for" block, numbered items, code-suffixed totals.
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, h - 60, inv.supplier_name)
        c.setFont("Helvetica", 9)
        c.drawString(50, h - 75, "Plot 7, Tejgaon I/A, Dhaka 1208  |  VAT Reg. 000412398-0101")
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, h - 105, "TAX INVOICE")
        c.setFont("Helvetica", 10)
        for k, (label, value) in enumerate((("Invoice Ref", inv.invoice_number),
                                            ("Issued", d.strftime("%d %b %Y")),
                                            ("Terms", "Net 30"),
                                            ("PO number", f"PO-{rng_po(inv)}"))):
            c.drawString(360, h - 105 - 16 * k, label)
            c.drawString(450, h - 105 - 16 * k, value)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, h - 135, "Prepared for")
        c.setFont("Helvetica", 10)
        c.drawString(50, h - 150, inv.customer_name)
        c.drawString(50, h - 164, "Accounts Payable Department")
        y = h - 215
        c.setFont("Helvetica-Bold", 9)
        for x, label in ((50, "#"), (70, "Item"), (320, "Qty"), (370, "Rate"), (470, "Line total")):
            c.drawString(x, y, label)
        c.setFont("Helvetica", 10)
        for n, li in enumerate(inv.line_items, 1):
            y -= 18
            c.drawString(50, y, str(n))
            c.drawString(70, y, li["description"])
            c.drawString(320, y, li["quantity"])
            c.drawString(370, y, f"{Decimal(li['unit_price']):,.2f}")
            c.drawString(470, y, f"{Decimal(li['amount']):,.2f}")
        y -= 36
        for label, value, bold in (("Net amount", inv.subtotal, False), (f"VAT {_rate(inv)}%", inv.tax, False),
                                   (f"Amount payable ({inv.currency})", inv.total, True)):
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 10)
            c.drawString(320, y, label)
            if value is not None:
                c.drawRightString(w - 50, y, f"{Decimal(value):,.2f}")
            y -= 18
        c.setFont("Helvetica", 8)
        c.drawString(50, 60, f"All amounts in {inv.currency}. Please quote the invoice reference with your payment.")

    elif layout == "receipt":
        # Narrow, centered, stacked item lines, number and date on one line without a date label.
        cx = w / 2
        c.setFont("Helvetica-Bold", 14)
        c.drawCentredString(cx, h - 60, inv.supplier_name.upper())
        c.setFont("Helvetica", 9)
        c.drawCentredString(cx, h - 74, "12/A Agrabad C/A, Chattogram  -  Hotline 09612-000111")
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(cx, h - 100, "SALES INVOICE")
        c.setFont("Helvetica", 10)
        left, right = cx - 140, cx + 140
        c.drawString(left, h - 122, f"No. {inv.invoice_number}")
        c.drawRightString(right, h - 122, d.strftime("%d-%b-%Y"))
        c.drawString(left, h - 140, "Customer")
        c.drawString(left, h - 154, inv.customer_name)
        y = h - 180
        c.line(left, y, right, y)
        for li in inv.line_items:
            y -= 16
            c.drawString(left, y, li["description"])
            y -= 14
            c.drawString(left + 12, y, f"{li['quantity']} x {Decimal(li['unit_price']):,.2f}")
            c.drawRightString(right, y, f"{Decimal(li['amount']):,.2f}")
        y -= 12
        c.line(left, y, right, y)
        for label, value, bold in (("Items total", inv.subtotal, False), ("VAT", inv.tax, False),
                                   ("GRAND TOTAL", inv.total, True)):
            y -= 18
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 10)
            c.drawString(left, y, label)
            if value is not None:
                c.drawRightString(right, y, f"{sym} {Decimal(value):,.2f}")
        c.setFont("Helvetica", 9)
        c.drawCentredString(cx, y - 30, "Paid by: Bank transfer  -  Goods once sold are not returnable")

    else:  # letter
        # European business letter: sender top-right, unlabeled recipient block, distractor dates, 1.234,50 numbers.
        c.setFont("Helvetica-Bold", 12)
        c.drawRightString(w - 50, h - 55, inv.supplier_name)
        c.setFont("Helvetica", 9)
        c.drawRightString(w - 50, h - 69, "Hauptstrasse 21, 10115 Berlin")
        c.drawRightString(w - 50, h - 81, "USt-IdNr. DE298765432")
        c.setFont("Helvetica", 10)
        c.drawString(50, h - 130, inv.customer_name)
        c.drawString(50, h - 144, "Attn. Procurement")
        c.drawString(50, h - 158, "Road 11, Banani, Dhaka 1213")
        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, h - 200, f"Invoice {inv.invoice_number}")
        c.setFont("Helvetica", 10)
        delivery = d - timedelta(days=4)
        c.drawString(50, h - 222, f"Delivery date: {delivery.strftime('%d %B %Y')}")
        c.drawString(50, h - 236, f"Date of issue: {d.strftime('%A, %d %B %Y')}")
        c.drawString(50, h - 250, f"Payment due: {(d + timedelta(days=14)).strftime('%d %B %Y')}")
        y = h - 290
        c.setFont("Helvetica-Bold", 9)
        for x, label in ((50, "Description"), (300, "Quantity"), (370, f"Unit price ({inv.currency})"),
                         (480, f"Total ({inv.currency})")):
            c.drawString(x, y, label)
        c.setFont("Helvetica", 10)
        for li in inv.line_items:
            y -= 18
            c.drawString(50, y, li["description"])
            c.drawString(300, y, li["quantity"])
            c.drawString(370, y, _eu(li["unit_price"]))
            c.drawString(480, y, _eu(li["amount"]))
        y -= 34
        for label, value, bold in (("Total excl. VAT", inv.subtotal, False), (f"VAT {_rate(inv)} %", inv.tax, False),
                                   ("Total incl. VAT", inv.total, True)):
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 10)
            c.drawString(300, y, label)
            if value is not None:
                c.drawRightString(w - 50, y, f"{_eu(value)} {inv.currency}")
            y -= 18
        c.setFont("Helvetica", 9)
        c.drawString(50, y - 20, "Please transfer the amount within 14 days. Kind regards, the accounts team.")


def rng_po(inv: TruthInvoice) -> str:
    return f"{sum(map(ord, inv.invoice_number)) % 9000 + 1000}"


def alt_pdf_bytes(invoices: list[TruthInvoice], layout: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for inv in invoices:
        draw_invoice_alt(c, inv, layout)
        c.showPage()
    c.save()
    return buf.getvalue()

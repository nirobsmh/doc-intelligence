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

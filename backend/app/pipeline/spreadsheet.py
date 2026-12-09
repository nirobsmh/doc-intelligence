"""XLSX / XLS / CSV ingestion.

Every sheet becomes a "page" of text (for search and LLM fallback). If a sheet looks like an
invoice ledger (has an invoice-number column and an amount column), its rows are read directly
into StructuredRecords. Multiple rows sharing an invoice number are treated as line items.
"""

import io
import re

import pandas as pd

from app.pipeline.types import CorruptFileError, PageText, StructuredRecord

# canonical field -> header synonyms (lowercase, punctuation stripped)
SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice number", "invoice no", "invoice", "inv no", "invoice id", "bill no", "invoice #", "inv"),
    "invoice_date": ("invoice date", "date", "bill date", "issue date"),
    "supplier_name": ("supplier", "supplier name", "vendor", "vendor name", "seller", "from"),
    "customer_name": ("customer", "customer name", "client", "buyer", "bill to", "billed to"),
    "subtotal": ("subtotal", "sub total", "net amount", "net"),
    "tax": ("tax", "vat", "gst", "tax amount", "vat amount"),
    "total": ("total", "grand total", "total amount", "amount due", "invoice total", "gross amount"),
    "currency": ("currency", "ccy", "cur"),
    "description": ("description", "item", "item description", "product", "service", "particulars"),
    "quantity": ("quantity", "qty", "units"),
    "unit_price": ("unit price", "price", "rate", "unit cost"),
    "amount": ("amount", "line total", "line amount", "line_total"),
}

INVOICE_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency")
LINE_FIELDS = ("description", "quantity", "unit_price", "amount")


def _norm_header(h: object) -> str:
    return re.sub(r"[^a-z0-9# ]+", " ", str(h).lower()).strip()


def map_columns(columns: list[object]) -> dict[str, str]:
    """Return canonical field -> original column name."""
    mapping: dict[str, str] = {}
    normed = {c: _norm_header(c) for c in columns}
    # Exact synonym matches first, then prefix matches.
    for field, syns in SYNONYMS.items():
        for col, n in normed.items():
            if col in mapping.values():
                continue
            if n in syns:
                mapping[field] = col
                break
    for field, syns in SYNONYMS.items():
        if field in mapping:
            continue
        for col, n in normed.items():
            if col in mapping.values():
                continue
            if any(n.startswith(s) for s in syns if len(s) > 3):
                mapping[field] = col
                break
    return mapping


def _find_header_row(raw: pd.DataFrame, scan_rows: int = 15) -> int:
    """Header = first row (within the top few) where most non-empty cells are text and match synonyms."""
    best_row, best_score = 0, -1
    for i in range(min(scan_rows, len(raw))):
        row = [v for v in raw.iloc[i].tolist() if pd.notna(v) and str(v).strip()]
        if len(row) < 2:
            continue
        score = len(map_columns(row)) * 2 + sum(isinstance(v, str) for v in row) / len(row)
        if score > best_score:
            best_row, best_score = i, score
    return best_row


def _clean_sheet(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.dropna(how="all").dropna(axis=1, how="all")
    if raw.empty:
        return raw
    raw = raw.reset_index(drop=True)
    h = _find_header_row(raw)
    header = [str(c).strip() if pd.notna(c) else f"col_{j}" for j, c in enumerate(raw.iloc[h].tolist())]
    df = raw.iloc[h + 1 :].copy()
    df.columns = header
    return df.dropna(how="all").reset_index(drop=True)


def _cell(v: object) -> object:
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def sheet_to_records(df: pd.DataFrame, sheet_name: str, sheet_index: int) -> list[StructuredRecord]:
    mapping = map_columns(list(df.columns))
    if "invoice_number" not in mapping or not ({"total", "amount", "subtotal"} & mapping.keys()):
        return []

    has_lines = "description" in mapping and ("amount" in mapping or "unit_price" in mapping)
    groups: dict[str, StructuredRecord] = {}
    for idx, row in df.iterrows():
        inv_no = _cell(row[mapping["invoice_number"]])
        if inv_no is None:
            continue
        inv_no = str(inv_no).removesuffix(".0") if isinstance(inv_no, float) else str(inv_no)
        rec = groups.get(inv_no)
        if rec is None:
            rec = StructuredRecord(
                source_ref=f"{sheet_name} row {int(idx) + 2}",
                page_number=sheet_index,
                fields={"invoice_number": inv_no},
            )
            groups[inv_no] = rec
        for f in INVOICE_FIELDS:
            if f in mapping and f != "invoice_number" and rec.fields.get(f) is None:
                rec.fields[f] = _cell(row[mapping[f]])
        if has_lines:
            item = {f: _cell(row[mapping[f]]) for f in LINE_FIELDS if f in mapping}
            if any(v is not None for v in item.values()):
                rec.line_items.append(item)
    return list(groups.values())


def _read_csv(data: bytes) -> pd.DataFrame:
    last: Exception | None = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(data), header=None, sep=None, engine="python", encoding=enc, dtype=object)
        except UnicodeDecodeError as e:
            last = e
        except Exception as e:
            raise CorruptFileError(f"Cannot parse CSV: {e}") from e
    raise CorruptFileError(f"Cannot decode CSV: {last}")


def ingest_spreadsheet(data: bytes, kind: str) -> tuple[list[PageText], list[StructuredRecord], list[str]]:
    warnings: list[str] = []
    try:
        if kind == "csv":
            sheets = {"CSV": _read_csv(data)}
        else:
            engine = "openpyxl" if kind == "xlsx" else "xlrd"
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, engine=engine)
    except CorruptFileError:
        raise
    except Exception as e:
        raise CorruptFileError(f"Cannot read {kind.upper()} file: {e}") from e

    pages: list[PageText] = []
    records: list[StructuredRecord] = []
    for i, (name, raw) in enumerate(sheets.items(), start=1):
        df = _clean_sheet(raw)
        if df.empty:
            warnings.append(f"Sheet '{name}' is empty")
            pages.append(PageText(page_number=i, text="", method="sheet" if kind != "csv" else "csv", label=str(name)))
            continue
        text = df.to_csv(index=False)
        pages.append(PageText(page_number=i, text=text, method="sheet" if kind != "csv" else "csv", label=str(name)))
        records.extend(sheet_to_records(df, str(name), i))
    return pages, records, warnings

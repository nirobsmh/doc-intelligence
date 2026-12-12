# Document Intelligence

[![CI](https://github.com/nirobsmh/doc-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/nirobsmh/doc-intelligence/actions/workflows/ci.yml)

Upload invoices, receipts, scanned PDFs, photos, Excel and CSV files; get structured, validated invoice
data you can review, correct, search and cross-verify.

**▶ Walkthrough video: https://youtu.be/jsAWM6_Zl0A**

![Review screen: extracted fields next to the source PDF, with the wrong total flagged](docs/screenshots/review.png)

## Results at a glance

Measured on labeled synthetic sets (details and reproduction steps in [Evaluation](#evaluation)):

| | Regex extractor (no LLM) | OpenAI `gpt-5.4-mini` |
|---|---|---|
| Field accuracy, layout the regex was tuned on (46 docs) | 99.1% | 98.7% |
| Field accuracy, **3 layouts never seen during development** (36 docs) | 13.2% | **97.6%** |
| Wrong totals flagged for review, unseen layouts | 0/9 | **9/9** |
| Corrupted files rejected cleanly | 2/2 | 2/2 |

The LLM is what makes the system work on layouts nobody wrote rules for. The regex extractor stays as a free,
offline fallback, and every value from either one goes through the same grounding check and validation.

## Features

- **Ingestion**: PDF (text layer + OCR for scanned pages), JPG/PNG/TIFF (multi-frame), XLSX/XLS (all sheets), CSV
  (delimiter/encoding sniffing). Corrupted, encrypted and disguised files fail cleanly.
- **AI extraction**: invoice number, date, supplier, customer, subtotal, tax, total, currency, line items —
  Claude or OpenAI (`LLM_PROVIDER`) with a strict JSON schema; nulls instead of guesses; per-field evidence and
  confidence; a grounding check that downgrades any value not present in the source text. Without a key it falls
  back to the regex extractor.
- **Validation**: missing/invalid fields, subtotal + tax ≠ total, line items ≠ subtotal, qty × price ≠ amount,
  duplicates, suspicious tax, future dates → `needs_review`.
- **Cross-verification**: PDF ↔ PDF and PDF ↔ Excel, matched by invoice number, field-by-field diff.
- **API + UI**: upload many files, live progress, review & correct (audited, re-validated), reprocess failed jobs,
  keyword filters + semantic/hybrid search.

Architecture, schema and design decisions: [docs/architecture.md](docs/architecture.md).

## Quick start (Docker)

```bash
cp .env.example .env          # set ANTHROPIC_API_KEY, or LLM_PROVIDER=openai + OPENAI_API_KEY, or LLM_PROVIDER=heuristic
docker compose up --build
```

- UI: http://localhost:3000 (set `FRONTEND_PORT` in `.env` if 3000 is taken, and add that origin to `CORS_ORIGINS`)
- API docs (OpenAPI): http://localhost:8000/docs
- Files to try: drag the contents of [`samples/`](samples/) into the UI. Its README says what each one shows
  (scan, poor photo, wrong total, duplicate, 6-invoice batch, Excel/CSV ledgers, unseen layouts, corrupted file).

With no API key set, it runs on the regex extractor. The first start downloads the embedding model for semantic
search, so the first documents take longer.

If you set `API_KEY` in `.env`, also build the frontend with `NEXT_PUBLIC_API_KEY` (demo only; see Security).

## Screenshots

| Upload and track | Search (keyword + semantic, fused) | Cross-verify PDF ↔ Excel |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Search](docs/screenshots/search.png) | ![Cross-verify](docs/screenshots/reconcile.png) |

## Local development

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 20+, Tesseract (`brew install tesseract` /
`apt install tesseract-ocr`), Docker (for Postgres + Redis).

```bash
docker compose up -d postgres redis
cd backend
uv sync
uv run uvicorn app.main:app --reload          # API on :8000
uv run rq worker --url redis://localhost:6379/0 documents   # worker (separate terminal)
```

```bash
cd frontend
npm install
npm run dev                                   # UI on :3000
```

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/documents` | Upload one or more files (multipart `files`), queued for processing → `202` |
| `GET` | `/api/documents` | List + keyword filters: `q`, `status`, `supplier`, `invoice_number`, `date_from`, `date_to`, `min_total`, `max_total`, `needs_review` |
| `GET` | `/api/documents/{id}` | Metadata, invoices, validation issues, corrections, processing history, pages |
| `GET` | `/api/documents/{id}/status` | Status, progress (0–1), error, attempts |
| `GET` | `/api/documents/{id}/results` | Structured extraction JSON |
| `GET` | `/api/documents/{id}/file` | Original file |
| `POST` | `/api/documents/{id}/reprocess` | Re-run the pipeline |
| `POST` | `/api/jobs/reprocess-failed` | Re-queue every failed document |
| `PATCH` | `/api/invoices/{id}` | Manual correction (audited, re-validated, version++) |
| `GET` | `/api/search?q=&mode=keyword\|semantic\|hybrid` | Full-text, vector, or reciprocal-rank-fused search |
| `POST` | `/api/reconcile` | Cross-verify two documents' invoices |

Example extraction result:

```json
{
  "invoice_number": "INV-2025-00001",
  "invoice_date": "2025-03-31",
  "supplier_name": "Globex Medical Supplies",
  "customer_name": "Cottage Home Care",
  "subtotal": "541.45", "tax": "81.22", "total": "622.67", "currency": "EUR",
  "line_items": [{"description": "Office chair", "quantity": "4.00", "unit_price": "121.57", "amount": "486.28"}],
  "field_confidence": {"invoice_number": "high", "total": "high", "supplier_name": "medium"},
  "needs_review": false,
  "issues": []
}
```

## Tests

```bash
cd backend
uv run pytest                                   # unit tests: ingestion, OCR, spreadsheets, extraction, validation
docker compose up -d postgres
TEST_DATABASE_URL=postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test uv run pytest  # + API tests
uv run pytest -m live_llm   # real extraction; runs the Claude and/or OpenAI test for whichever key is set
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the unit and API tests against Postgres with
Tesseract installed, regenerates the dataset and runs the heuristic evaluation (the report appears in the job
summary), and lints and builds the frontend.

Latest results and what each test file covers: [docs/test-results.md](docs/test-results.md).

## Evaluation

```bash
cd backend
uv run python -m eval.generate_dataset --n 40   # labeled synthetic dataset (see below)
uv run python -m eval.run_eval                  # writes eval/results/report.md + JSON
uv run python -m eval.generate_dataset --seed 2027 --out eval/heldout   # held-out set
uv run python -m eval.run_eval --dataset eval/heldout                   # writes eval/results/report-heldout.md
uv run python -m eval.generate_dataset --unseen --n 36 --seed 99 --out eval/unseen   # 3 layouts never tuned on
LLM_PROVIDER=openai uv run python -m eval.run_eval --dataset eval/unseen  # writes report-unseen-openai.md
```

The dataset generator produces documents with known ground truth: digital PDFs, scanned PDFs, poor-quality
phone photos (rotation, blur, noise, JPEG artefacts), PNG/TIFF, a 6-invoice batch PDF, Excel ledgers with title
rows and multiple sheets, a semicolon/latin-1 CSV, injected errors (wrong total, missing total, duplicate) and
corrupted files. The report measures field accuracy, invoice and line-item recall, validation recall, document
success/failure rate and processing time per document/page.

### Results (heuristic extractor, no LLM)

46 labeled documents per set, plus 2 corrupted files per set:

| Metric | Baseline | After OCR fixes | Held-out set |
|---|---|---|---|
| Field accuracy (all fields) | 92.9% | 99.1% | 99.6% |
| Supplier name | 64.2% | 100% | 100% |
| Poor-quality phone photos | 71.9% | 95.3% | 96.9% |
| Scanned PDFs | 84.4% | 96.9% | 100% |
| Invoice recall / line-item recall | 100% / 97.3% | 100% / 97.7% | 100% / 96.9% |
| Injected errors flagged / corrupted files rejected | 10/10, 2/2 | 10/10, 2/2 | 10/10, 2/2 |

What changed between the baseline and the second column:

- **OCR**: horizontal table rules are removed before Tesseract runs. A text row touching a rule, usually
  Subtotal, was being dropped.
- **Extraction**: OCR-garbled labels are matched by glyph class ("Subtotat", "Oate", "Cunency", "Bilt To"), and a
  labeled currency code is snapped to a known ISO code ("BOT" → BDT). The "INVOICE" title is removed from the
  letterhead line when OCR merges them.

The remaining errors are genuine OCR character errors ("Schoo!", "2083.50" for 2053.50). The totals-consistency
check flags those invoices for manual review, so they are caught rather than silently accepted.

These numbers were measured on macOS. On Linux (CI and the Docker image) the main set scores 98.9% field accuracy
and 97.0% line-item recall. The generated files are byte-identical on both platforms, but OCR reads the customer
name on one poor phone photo (`photo_poor_037.jpg`) differently, even with the same Tesseract version (5.5.0).

**Limitations.** I tuned these fixes on the first set, so the held-out set (a different seed, never examined) is
the fairer number. Both sets come from the same generator and invoice layout, so they measure robustness to scan
and photo noise, not to unseen layouts. The [unseen-layout set](#results-on-unseen-layouts) below measures that.

### Results with an LLM (OpenAI `gpt-5.4-mini`)

Two LLM providers are implemented behind the same interface: `AnthropicExtractor` (Claude) and
`OpenAIExtractor` (`OPENAI_MODEL`, default `gpt-5.4-mini`). Both send the same prompt, use structured outputs with
the same `ExtractionBatch` schema, and go through the same grounding check and validation. Live numbers below are
for OpenAI on the main set; the Claude path is covered by mocked unit tests only, since no Anthropic key was
available.

| Metric | Heuristic | OpenAI `gpt-5.4-mini` |
|---|---|---|
| Field accuracy (all fields) | 99.1% | 98.7% |
| Poor-quality phone photos | 95.3% | 92.2% |
| Scanned PDFs | 96.9% | 96.9% |
| Digital PDFs, images, Excel, CSV, batch PDF | 100% | 100% |
| Invoice recall / line-item recall | 100% / 97.7% | 100% / 99.7% |
| Injected errors flagged / corrupted files rejected | 10/10, 2/2 | 10/10, 2/2 |
| Seconds per document (p50 / p95) | 0.29 / 0.55 | 3.1 / 5.7 |

What the comparison shows:

- **Both miss the same five fields.** Each is an OCR character error in the source text, so neither extractor
  can recover the true value from text alone. Validation flags these invoices for review either way.
- **The LLM's two extra misses are currency on poor photos.** OCR read "Currency: BDT" as "Cunency: BOT". The
  heuristic extractor snaps "BOT" to the nearest known ISO code; the model follows the prompt's "copy exactly"
  rule and does not.
- **The LLM is better at line items** (99.7% vs 97.7%).
- **The heuristic is about 10× faster and free**, but only because these documents share one generated layout.
  The next section shows what happens when they don't.

### Results on unseen layouts

The set above flatters the heuristic extractor: every document uses the one layout its patterns were tuned on.
So I added 36 documents in three layouts that no part of the system was tuned on (`--unseen` in
`generate_dataset.py`), each as a digital PDF, a good scan, a poor phone photo and a PDF with a wrong total:

- **modern**: label/value grid ("Invoice Ref", "Issued"), an unlabeled "Prepared for" block, numbered item rows,
  "Net amount" / "VAT 15%" / "Amount payable (BDT)".
- **receipt**: narrow and centered; number and date on one line with no date label; two-line item rows
  ("8 x 51.10"); "Items total" / "GRAND TOTAL" with US$, Tk. or € prefixes.
- **letter**: European letter with the recipient block unlabeled, a delivery date and a due date around the
  "Date of issue", and amounts written `1.234,50`.

Supplier and customer names are also new, so nothing can be matched from memory.

| Metric | Heuristic | OpenAI `gpt-5.4-mini` |
|---|---|---|
| Field accuracy (all fields) | 13.2% | 97.6% |
| Digital PDFs / scans / poor photos | 11.8% / 12.5% / 16.7% | 99.3% / 98.6% / 93.1% |
| Invoice recall | 33.3% | 100% |
| Line-item recall | 0% | 95.6% |
| Injected wrong totals flagged | 0/9 | 9/9 |

The regex extractor collapses: it finds no dates, customers, subtotals or line items once the labels change.
OpenAI keeps every invoice number, date, subtotal and total correct, and picks the issue date over the delivery and
due dates in every letter. Its 7 wrong fields out of 288:

- 4 customer names: three garbled by OCR on poor photos, and one on a digital PDF where the model merged
  "Old Town Physiotherapy" with the "Accounts Payable Department" line under it.
- 1 supplier name and 1 currency, both OCR errors on poor photos.
- 1 tax: OCR read VAT "0.00" as "0.60". Subtotal + tax then no longer equals the total, so validation flags it.

This is the result that justifies the LLM: the heuristic is only usable on layouts it was written for.

To reproduce, set the provider's key in `.env`, then:

```bash
LLM_PROVIDER=openai uv run python -m eval.run_eval      # or LLM_PROVIDER=anthropic
```

The eval stops with an error if the requested LLM cannot start, rather than quietly measuring the heuristic
extractor.

Full reports in [`backend/eval/results/`](backend/eval/results/): `report.md`, `report-heldout.md` and
`report-unseen.md` (heuristic), and `report-openai.md` and `report-unseen-openai.md` (OpenAI).

## Security notes

- `X-API-Key` auth; CORS limited to the UI origin; upload size/count limits; magic-byte type checks;
  server-generated storage paths; non-root containers; secrets only via env.
- `NEXT_PUBLIC_API_KEY` exposes the key to the browser — acceptable for a demo; in production the UI should call a
  server-side proxy that holds the key, with real user auth (OIDC).

## AI-assisted development

See [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

# Document Intelligence

Upload invoices, receipts, scanned PDFs, photos, Excel and CSV files; get structured, validated invoice
data you can review, correct, search and cross-verify.

- **Ingestion**: PDF (text layer + OCR for scanned pages), JPG/PNG/TIFF (multi-frame), XLSX/XLS (all sheets), CSV
  (delimiter/encoding sniffing). Corrupted, encrypted and disguised files fail cleanly.
- **AI extraction**: invoice number, date, supplier, customer, subtotal, tax, total, currency, line items —
  Claude with a strict JSON schema; nulls instead of guesses; per-field evidence and confidence; a grounding check
  that downgrades any value not present in the source text.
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

If you set `API_KEY` in `.env`, also build the frontend with `NEXT_PUBLIC_API_KEY` (demo only; see Security).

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

## Evaluation

```bash
cd backend
uv run python -m eval.generate_dataset --n 40   # labeled synthetic dataset (see below)
uv run python -m eval.run_eval                  # writes eval/results/report.md + JSON
uv run python -m eval.generate_dataset --seed 2027 --out eval/heldout   # held-out set
uv run python -m eval.run_eval --dataset eval/heldout                   # writes eval/results/report-heldout.md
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

**Limitations.** I tuned these fixes on the first set, so the held-out set (a different seed, never examined) is
the fairer number. Both sets come from the same generator and invoice layout, so they measure robustness to scan
and photo noise, not to unseen layouts. Unfamiliar layouts are what the LLM extractor is for.

**LLM extractors.** Two LLM providers are implemented behind the same interface: `AnthropicExtractor` (Claude)
and `OpenAIExtractor` (`OPENAI_MODEL`, default `gpt-5.4-mini`). Both send the same prompt, use structured outputs
with the same `ExtractionBatch` schema, and their results go through the same grounding check and validation.
Unit tests cover both with mocked clients. Live numbers aren't in this report yet because no API credentials were
available while building it. To produce them, set the provider's key in `.env`, then:

```bash
LLM_PROVIDER=anthropic uv run python -m eval.run_eval   # or LLM_PROVIDER=openai
```

Full reports: [`backend/eval/results/report.md`](backend/eval/results/report.md) and
[`backend/eval/results/report-heldout.md`](backend/eval/results/report-heldout.md).

## Security notes

- `X-API-Key` auth; CORS limited to the UI origin; upload size/count limits; magic-byte type checks;
  server-generated storage paths; non-root containers; secrets only via env.
- `NEXT_PUBLIC_API_KEY` exposes the key to the browser — acceptable for a demo; in production the UI should call a
  server-side proxy that holds the key, with real user auth (OIDC).

## AI-assisted development

See [AI_DISCLOSURE.md](AI_DISCLOSURE.md).

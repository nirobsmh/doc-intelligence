# Test results

## Summary

| Where | Result |
|---|---|
| GitHub Actions, Linux, Postgres + Tesseract ([latest run](https://github.com/nirobsmh/doc-intelligence/actions/workflows/ci.yml)) | **65 passed, 2 skipped** (the live LLM tests, since CI has no API key) |
| Local, macOS, Postgres via Docker | **65 passed, 2 skipped** in 7.5 s |
| Live LLM test, OpenAI `gpt-5.4-mini` (run locally with a key) | **1 passed** in 7.8 s |
| Live LLM test, Claude | Not run: no Anthropic key was available. The Claude path is covered by mocked tests. |

CI also lints and builds the frontend and runs the heuristic evaluation on every push. Its report appears in the
job summary (98.9% field accuracy on Linux; see the README for why macOS gives 99.1%).

To reproduce:

```bash
cd backend
uv run pytest                                   # 60 unit tests, no services needed
docker compose up -d postgres
TEST_DATABASE_URL=postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test uv run pytest   # + 5 API tests
OPENAI_API_KEY=... uv run pytest -m live_llm    # real extraction against the API
```

## What the tests cover

**Ingestion and OCR** (`tests/test_ingest.py`, 22 tests)

- File type detection from magic bytes, not extensions; rejects binaries, disguised and garbage files
- Digital PDFs use the text layer; scanned PDFs fall back to OCR
- A skewed, noisy phone photo still yields the correct total
- Multi-page PDFs keep page order; multi-frame TIFFs become pages
- Corrupted and truncated PDFs, images and spreadsheets raise clean errors
- Excel: multiple sheets, title rows above the header, header synonyms, non-ledger sheets ignored
- CSV: semicolon delimiter and Latin-1 encoding detected
- Long documents are split into segments at each new invoice number, within a size cap

**Extraction and validation** (`tests/test_extract_validate.py`, 40 tests)

- Heuristic extractor: digital invoices, OCR-garbled labels, non-invoices return nothing
- Claude and OpenAI extractors with mocked clients: parsed output, refusals, truncated output, missing parse
- Provider selection, and fallback to the heuristic extractor when no key is set (with the real SDKs)
- Grounding check flags values that don't appear in the source text
- Amount parsing (`$ 1,234.50`, `1.234,50`, `Tk 12,000`, `(45.00)`) and dates (ISO, day-first `04/03/2025`,
  `March 4, 2025`); unparseable values are recorded, never guessed
- Validation: missing required fields, subtotal + tax ≠ total, line items ≠ subtotal, qty × price ≠ amount,
  rounding tolerance, duplicates, future dates
- OCR-garbled currency codes are snapped to real ISO codes (`BOT` → BDT); unknown codes become null
- End to end: a PDF with a wrong total is flagged for review
- Live tests (skipped without a key): real extraction of a generated invoice; the invoice number and total must
  match its ground truth

**API, against a real Postgres** (`tests/test_api.py`, 5 tests)

- Full flow: upload → process → results → manual correction (audited, re-validated) → search
- A corrupted file fails cleanly and can be reprocessed
- Uploading the same invoice twice is flagged as a duplicate
- Unsupported files are rejected; requests without the API key are refused

## Local run output

```
collected 67 items

tests/test_api.py .....                                                  [  7%]
tests/test_extract_validate.py ..........................s............s  [ 67%]
tests/test_ingest.py ......................                              [100%]

=========================== short test summary info ============================
SKIPPED [1] tests/test_extract_validate.py:217: ANTHROPIC_API_KEY not set
SKIPPED [1] tests/test_extract_validate.py:342: OPENAI_API_KEY not set
======================== 65 passed, 2 skipped in 7.54s =========================
```

With an OpenAI key set (`pytest -m live_llm -k openai -v`):

```
collecting ... collected 67 items / 66 deselected / 1 selected
tests/test_extract_validate.py::test_live_openai_extraction PASSED
======================= 1 passed, 66 deselected in 7.80s =======================
```

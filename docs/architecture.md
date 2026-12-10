# Architecture

## System overview

```mermaid
flowchart LR
    U[Reviewer<br/>Next.js UI] -->|REST + X-API-Key| API[FastAPI]
    API -->|store file| FS[(File storage<br/>volume / S3)]
    API -->|metadata, results| PG[(PostgreSQL<br/>+ pgvector + FTS)]
    API -->|enqueue job| R[(Redis queue)]
    R --> W1[RQ worker 1]
    R --> W2[RQ worker N]
    subgraph Worker pipeline
      direction TB
      D[Detect type<br/>magic bytes] --> I{Ingest}
      I -->|PDF text layer| T[PyMuPDF]
      I -->|scanned page / image| O[OpenCV preprocess<br/>+ Tesseract OCR]
      I -->|XLSX/XLS/CSV| S[pandas + openpyxl/xlrd<br/>header + column mapping]
      T & O --> SEG[Segment pages<br/>into invoices]
      SEG --> X[LLM extraction<br/>Claude or OpenAI structured output]
      S -->|ledger rows| N
      X --> N[Normalize + grounding check]
      N --> V[Validate rules<br/>+ duplicate lookup]
      V --> E[Embed chunks<br/>fastembed]
    end
    W1 & W2 --> FS
    W1 & W2 --> PG
    X -.->|HTTPS| LLM[Claude API / OpenAI API]
```

## Processing pipeline

| Stage | What happens | Why |
|---|---|---|
| Upload | Extension allow-list, magic-byte sniffing, size limit, server-generated storage name, SHA-256 | Never trust client filename/MIME; corrupted or disguised files rejected before queueing |
| Queue | One RQ job per document; API returns `202` immediately | OCR/LLM work never blocks requests; workers scale horizontally (`replicas`) |
| Ingest PDF | Per page: text layer if ≥ 25 chars, else render at 300 dpi and OCR in a thread pool | Mixed digital/scanned PDFs; 1000-page batches OCR in parallel |
| OCR | Grayscale → upscale → median denoise → deskew → adaptive threshold; retry on raw image if confidence low; keep best | Poor photos/scans; per-page confidence is stored |
| Spreadsheets | All sheets; header row detection (title rows above headers); header synonyms → canonical fields; rows grouped by invoice number into line items | Ledger rows are already structured — no LLM call, exact values, cheap |
| Segment | Split pages into invoice-sized segments on invoice-number change / "Page 1 of N"; size cap | A 1000-page PDF holds many invoices; small segments = parallel, cheap LLM calls |
| Extract | Claude or OpenAI (`LLM_PROVIDER`) with a strict JSON schema (Pydantic → `output_format` / `response_format`), nullable fields, per-field evidence + confidence; low-OCR pages also sent as images | Schema-valid output; "null instead of guess" contract |
| Normalize | Decimal money parsing (`1.234,50`, `(45.00)`, `Tk 12,000`), dates, ISO currency; **grounding check**: every value must appear in the source text or it is downgraded to low confidence | Catches hallucinated values |
| Validate | Missing/invalid fields, subtotal + tax = total, Σ line items = subtotal, qty × price = amount, negative/suspicious tax, future dates, duplicates (supplier + number) | Flags records for manual review |
| Index | Invoice summaries + page chunks embedded (bge-small, 384-d) into pgvector; full text into a generated `tsvector` | Hybrid keyword + semantic search |

Every stage writes a `processing_events` row (status + duration), which powers the history
tab and the processing-time metrics.

## Database schema

```mermaid
erDiagram
    documents ||--o{ pages : has
    documents ||--o{ invoices : contains
    documents ||--o{ processing_events : logs
    documents ||--o{ chunks : indexed_as
    invoices ||--o{ validation_issues : has
    invoices ||--o{ corrections : audited_by
    invoices ||--o{ chunks : summarized_in

    documents {
        uuid id PK
        text filename
        text file_type "pdf|image|xlsx|xls|csv"
        text sha256
        text storage_path
        enum status "queued|processing|completed|needs_review|failed"
        float progress
        int page_count
        text error
        int attempts
        text text "full extracted text"
        tsvector tsv "generated, GIN index"
        jsonb meta
    }
    pages {
        int id PK
        uuid document_id FK
        int page_number
        text label "sheet name"
        text method "pdf_text|ocr|sheet|csv"
        float ocr_confidence
        text text
    }
    invoices {
        uuid id PK
        uuid document_id FK
        text source_ref "pages 3-4 / Sheet1 row 12"
        text invoice_number
        date invoice_date
        text supplier_name
        text customer_name
        numeric subtotal
        numeric tax
        numeric total
        text currency
        jsonb line_items
        jsonb field_confidence
        jsonb raw_extraction
        text extractor
        text dedupe_key
        bool needs_review
        int version
    }
    validation_issues {
        int id PK
        uuid invoice_id FK
        text code
        enum severity "error|warning"
        text field
        text message
    }
    corrections {
        int id PK
        uuid invoice_id FK
        text field
        text old_value
        text new_value
        text corrected_by
        timestamptz created_at
    }
    processing_events {
        int id PK
        uuid document_id FK
        text stage
        text status
        text message
        int duration_ms
    }
    chunks {
        int id PK
        uuid document_id FK
        uuid invoice_id FK
        int page_number
        text content
        vector embedding "384-d, HNSW cosine"
    }
```

## Design decisions

- **Python backend (FastAPI) instead of NestJS.** OCR, PDF, image and spreadsheet tooling is Python-native;
  one language for API and workers avoids a cross-service boundary for every job.
- **PostgreSQL + pgvector instead of a separate vector DB.** One store for relational data, full-text
  (`tsvector`) and vectors; transactional consistency between results and their embeddings; fewer moving parts.
- **RQ over Celery.** Simple, Redis-only, good enough for one job type; the queue interface is one function
  (`enqueue_document`) so swapping to Celery/BullMQ is local.
- **Spreadsheets bypass the LLM** when columns map to invoice fields: exact values, zero cost.
- **Heuristic extractor** keeps the system functional without an API key and is the baseline in the evaluation.
- **Line items as JSONB**: always read/written with their invoice; avoids a join-heavy table for a list that is
  rarely queried on its own.

## Scaling to ~1000-page documents and high volume

- Pages are classified individually; only scanned pages are OCR'd, in a thread pool (`OCR_WORKERS`).
- Segments are extracted concurrently (I/O-bound LLM calls).
- Workers are stateless; add replicas. Next step for very large batches: fan out one job per page range
  and aggregate (RQ dependencies / Celery chords).
- Progress writes are throttled (≤ 1/s) to avoid DB churn.

## Security

- API key auth (`X-API-Key`, constant-time compare); CORS restricted to the frontend origin.
- Upload limits (size, count), extension allow-list + magic-byte check, server-side storage names (no path traversal),
  non-root containers.
- Secrets only via environment (`.env` is git-ignored); no document content in logs.
- Search snippets rendered as text in the UI (only `<mark>` honoured) — no HTML injection from document content.
- Production next steps: per-user auth (OIDC) and RBAC, S3 with SSE, malware scanning of uploads, rate limiting,
  audit retention policy.

# AI usage disclosure

## In the product

Invoice field extraction uses an LLM chosen with `LLM_PROVIDER`: the Claude API (`claude-opus-5-5`, set with
`LLM_MODEL`) or the OpenAI API (`gpt-5.4-mini`, set with `OPENAI_MODEL`). Both get the same prompt and schema.
Without credentials (`LLM_PROVIDER=heuristic`), a regex and OCR-tolerant extractor with no AI is used instead.
The README reports evaluation numbers for the heuristic extractor and for OpenAI `gpt-5.4-mini`, including a
set of unseen layouts. Both LLM paths
have mocked unit tests; the Claude path has not been run live.
The exact prompt is `SYSTEM_PROMPT` in [`backend/app/pipeline/extract.py`](backend/app/pipeline/extract.py); the
output schema is `ExtractionBatch` in [`backend/app/schemas.py`](backend/app/schemas.py) and is enforced with
structured outputs. Key prompt rules:

- one entry per invoice found; an empty list if none
- copy values exactly; never invent or compute; `null` + a note when absent or ambiguous
- amounts as plain decimal strings; ISO dates only when unambiguous; ISO 4217 currency
- an evidence entry (exact source text + confidence) for every non-null field

Model output is never trusted blindly: values are re-parsed (Decimal, dates), checked against the source text
(grounding), and validated arithmetically before a record can be marked complete.

## In development

<!-- Fill in honestly before submitting. Example: -->
This project was built with the help of Claude Code (Anthropic) as a coding assistant: scaffolding the repository
structure, drafting modules and tests, and reviewing code. Design decisions, review of all generated code,
testing, and the evaluation were done by me. Main prompts used:

1. "Scaffold an AI document-intelligence system for invoices: FastAPI + RQ workers + Postgres/pgvector + Next.js…"
2. _(add the prompts you use over the coming days)_

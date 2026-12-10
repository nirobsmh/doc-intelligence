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

I built this with Claude Code (Anthropic) as a pair programmer, and most of the code was written by it.
I chose the architecture and scope, decided what to build next, ran the system locally, and reviewed and
committed every change myself.

What Claude Code did:

- wrote most of the backend, frontend, tests and Docker setup from my instructions
- built the synthetic dataset generator and the evaluation harness, ran the evaluations and summarized the
  failures, which then drove the OCR and extractor fixes
- found and fixed bugs, including one caught by a fresh-clone test before submission: with no API key, every
  document failed instead of falling back to the regex extractor
- drafted the README and architecture docs, which I edited

What I did:

- set the stack and requirements (FastAPI + RQ + Postgres/pgvector + Next.js, LLM extraction with validation)
- asked for the specific changes listed below, and pushed back where results didn't hold up, for example
  asking for a test set with unseen layouts once the first set looked too easy for the regex extractor
- ran the stack, uploaded documents, reviewed the diffs and made the commits

Main prompts, in order (lightly shortened):

1. "Scaffold an AI document-intelligence system for invoices: FastAPI + RQ workers + Postgres/pgvector + Next.js…"
2. Improve the heuristic extractor using the evaluation failures.
3. Explain how the project works and how to test it locally; fix the Docker issues I hit.
4. "Do I need to add an LLM for this?"
5. "Can I use an OpenAI API key? Maybe you can add an option for that."
6. Add a test set with different invoice layouts.
7. "Before emailing, can we do anything to make this submission better?" (led to the fresh-clone test, the
   `samples/` folder, screenshots and CI)

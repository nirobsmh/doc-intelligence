# Evaluation report

Run at 2026-12-10T10:46:02 with extractor `openai:gpt-5.4-mini` on 46 labeled documents from `dataset`
(plus 2 deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | 100.0% |
| Document failure rate | 0.0% |
| Corrupted files rejected cleanly | 2/2 |
| Invoice recall | 100.0% |
| Field accuracy (all fields) | 98.7% |
| Line-item recall | 99.7% |
| Injected errors flagged by validation | 10/10 |
| Seconds per document (p50 / p95) | 3.139 / 5.678 |
| Seconds per page (p50 / p95) | 3.088 / 4.563 |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 100.0% |
| invoice_date | 100.0% |
| supplier_name | 100.0% |
| customer_name | 97.0% |
| subtotal | 97.0% |
| tax | 100.0% |
| total | 98.5% |
| currency | 97.0% |

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
| pdf_digital | 100.0% |
| pdf_scanned | 96.9% |
| image_poor | 92.2% |
| image_good | 100.0% |
| pdf_multi | 100.0% |
| xlsx | 100.0% |
| csv | 100.0% |

## Failures

- none

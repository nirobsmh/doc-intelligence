# Evaluation report

Run at 2026-12-10T10:51:32 with extractor `openai:gpt-5.4-mini` on 36 labeled documents from `unseen`
(plus 0 deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | 100.0% |
| Document failure rate | 0.0% |
| Corrupted files rejected cleanly | 0/0 |
| Invoice recall | 100.0% |
| Field accuracy (all fields) | 97.6% |
| Line-item recall | 95.6% |
| Injected errors flagged by validation | 9/9 |
| Seconds per document (p50 / p95) | 3.096 / 5.495 |
| Seconds per page (p50 / p95) | 3.096 / 5.495 |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 100.0% |
| invoice_date | 100.0% |
| supplier_name | 97.2% |
| customer_name | 88.9% |
| subtotal | 100.0% |
| tax | 97.2% |
| total | 100.0% |
| currency | 97.2% |

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
| pdf_digital | 99.3% |
| pdf_scanned | 98.6% |
| image_poor | 93.1% |

## Failures

- none

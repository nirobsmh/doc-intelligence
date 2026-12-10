# Evaluation report

Run at 2026-12-09T00:23:47 with extractor `heuristic:regex` on 46 labeled documents from `heldout`
(plus 2 deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | 100.0% |
| Document failure rate | 0.0% |
| Corrupted files rejected cleanly | 2/2 |
| Invoice recall | 100.0% |
| Field accuracy (all fields) | 99.6% |
| Line-item recall | 96.9% |
| Injected errors flagged by validation | 10/10 |
| Seconds per document (p50 / p95) | 0.267 / 0.574 |
| Seconds per page (p50 / p95) | 0.267 / 0.574 |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 100.0% |
| invoice_date | 100.0% |
| supplier_name | 100.0% |
| customer_name | 98.5% |
| subtotal | 100.0% |
| tax | 98.5% |
| total | 100.0% |
| currency | 100.0% |

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
| pdf_digital | 100.0% |
| pdf_scanned | 100.0% |
| image_poor | 96.9% |
| image_good | 100.0% |
| pdf_multi | 100.0% |
| xlsx | 100.0% |
| csv | 100.0% |

## Failures

- none

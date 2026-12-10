# Evaluation report

Run at 2026-12-09T00:24:23 with extractor `heuristic:regex` on 46 labeled documents from `dataset`
(plus 2 deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | 100.0% |
| Document failure rate | 0.0% |
| Corrupted files rejected cleanly | 2/2 |
| Invoice recall | 100.0% |
| Field accuracy (all fields) | 99.1% |
| Line-item recall | 97.7% |
| Injected errors flagged by validation | 10/10 |
| Seconds per document (p50 / p95) | 0.285 / 0.545 |
| Seconds per page (p50 / p95) | 0.285 / 0.545 |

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
| currency | 100.0% |

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
| pdf_digital | 100.0% |
| pdf_scanned | 96.9% |
| image_poor | 95.3% |
| image_good | 100.0% |
| pdf_multi | 100.0% |
| xlsx | 100.0% |
| csv | 100.0% |

## Failures

- none

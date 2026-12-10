# Evaluation report

Run at 2026-12-10T10:49:21 with extractor `heuristic:regex` on 36 labeled documents from `unseen`
(plus 0 deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | 61.1% |
| Document failure rate | 38.9% |
| Corrupted files rejected cleanly | 0/0 |
| Invoice recall | 33.3% |
| Field accuracy (all fields) | 13.2% |
| Line-item recall | 0.0% |
| Injected errors flagged by validation | 0/9 |
| Seconds per document (p50 / p95) | 0.222 / 1.071 |
| Seconds per page (p50 / p95) | 0.222 / 1.071 |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 33.3% |
| invoice_date | 0.0% |
| supplier_name | 30.6% |
| customer_name | 0.0% |
| subtotal | 0.0% |
| tax | 11.1% |
| total | 11.1% |
| currency | 19.4% |

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
| pdf_digital | 11.8% |
| pdf_scanned | 12.5% |
| image_poor | 16.7% |

## Failures

- `letter_photo_poor_002.jpg`: no invoice extracted
- `letter_scan_005.pdf`: no invoice extracted
- `letter_digital_008.pdf`: no invoice extracted
- `modern_scan_009.pdf`: no invoice extracted
- `letter_bad_total_011.pdf`: no invoice extracted
- `letter_photo_poor_014.jpg`: no invoice extracted
- `letter_scan_017.pdf`: no invoice extracted
- `letter_digital_020.pdf`: no invoice extracted
- `modern_scan_021.pdf`: no invoice extracted
- `letter_bad_total_023.pdf`: no invoice extracted
- `letter_photo_poor_026.jpg`: no invoice extracted
- `letter_scan_029.pdf`: no invoice extracted
- `letter_digital_032.pdf`: no invoice extracted
- `letter_bad_total_035.pdf`: no invoice extracted

# Sample files

Synthetic documents for trying the system: drag them into the UI at http://localhost:3000.
They come from the evaluation generator (`backend/eval/generate_dataset.py`), so every
company, person and amount is made up.

| File | What it shows |
|---|---|
| `01_digital_invoice.pdf` | Digital PDF with a text layer: the fast path, no OCR |
| `02_scanned_invoice.pdf` | Scanned PDF (image only): OpenCV cleanup, then Tesseract OCR |
| `03_phone_photo_poor_quality.jpg` | Skewed, noisy, low-contrast phone photo |
| `04_wrong_total.pdf` | Subtotal + tax doesn't equal the printed total, so it's flagged for review |
| `05_missing_total.pdf` | Required field missing, so it's flagged for review |
| `06_batch_6_invoices.pdf` | Six invoices in one PDF, split into six records |
| `07_duplicate_of_batch.pdf` | Repeats an invoice from `06`: upload `06` first, then this one is flagged as a duplicate |
| `08_ledger.xlsx` | Excel sheet with one invoice per row |
| `09_ledger_semicolon_latin1.csv` | CSV with `;` delimiters and Latin-1 encoding, both detected automatically |
| `10_layout_modern.pdf`, `11_layout_receipt.pdf`, `12_layout_letter.pdf` | Layouts the heuristic extractor was never tuned on (see "Results on unseen layouts" in the main README) |
| `13_corrupted.pdf` | Truncated file: the job fails cleanly with an error message instead of crashing the worker |
| `14_batch_ledger.xlsx` | The same six invoices as `06` in a spreadsheet: pick both on the Cross-verify page to compare them field by field |

Without an LLM key the regex extractor is used: `01`–`09` extract correctly (it rates some
fields low-confidence, so those invoices also land in the review queue), but the unseen
layouts `10`–`12` mostly don't. With Claude or OpenAI configured, all of them do.

"""Run the real pipeline over the labeled dataset and report measured metrics.

    uv run python -m eval.run_eval                 # uses LLM_PROVIDER from .env
    LLM_PROVIDER=heuristic uv run python -m eval.run_eval
    uv run python -m eval.run_eval --dataset eval/heldout       # report goes to results/report-heldout.md

Metrics:
- field accuracy: per field, extracted value == label after normalization (exact for amounts/dates)
- invoice recall: labeled invoices that were found (matched by invoice number, else by total)
- line-item accuracy: fraction of labeled line items whose amount was extracted
- validation recall: injected errors that the validator flagged
- document success rate / failure rate, processing time per document and per page (p50/p95)
Writes eval/results/<timestamp>.json and eval/results/report.md.
"""

import argparse
import json
import re
import statistics
import time
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from app.config import get_settings
from app.models import Document
from app.pipeline.detect import detect_file_type
from app.pipeline.extract import get_extractor
from app.pipeline.validate import dedupe_key, validate
from app.services.processing import extract_invoices, ingest

DATASET = Path(__file__).parent / "dataset"
RESULTS = Path(__file__).parent / "results"
FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency")


def _norm_text(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v).lower()) if v is not None else ""


def field_equal(f: str, pred, truth) -> bool:
    if truth is None:
        return pred is None
    if pred is None:
        return False
    if f in ("subtotal", "tax", "total"):
        return Decimal(str(pred)) == Decimal(str(truth))
    if f == "invoice_date":
        return str(pred) == str(truth)
    return _norm_text(pred) == _norm_text(truth)


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=DATASET, help="directory with files + labels.json")
    args = ap.parse_args()
    dataset: Path = args.dataset
    labels = json.loads((dataset / "labels.json").read_text())
    extractor = get_extractor()
    settings = get_settings()
    if settings.llm_provider != "heuristic" and extractor.name.startswith("heuristic"):
        # The app degrades to the heuristic extractor when the LLM is unavailable; an eval must not.
        raise SystemExit(f"LLM_PROVIDER={settings.llm_provider} but that extractor could not start (see warning above). "
                         "Set its API key in .env, or run with LLM_PROVIDER=heuristic.")

    field_hits: dict[str, list[bool]] = defaultdict(list)
    kind_field_hits: dict[str, list[bool]] = defaultdict(list)
    line_hits: list[bool] = []
    found_invoices, total_invoices = 0, 0
    issue_expected, issue_caught = 0, 0
    doc_times, page_times = [], []
    successes, failures, expected_failures_ok = 0, 0, 0
    seen_keys: set[str] = set()
    per_file = []

    for item in labels:
        path = dataset / item["file"]
        data = path.read_bytes()
        start = time.perf_counter()
        error = None
        preds = []
        pages = 0
        try:
            kind = detect_file_type(item["file"], data[:16])
            doc = Document(file_type=kind)
            result = ingest(doc, data, lambda _f: None)
            pages = result.page_count
            preds = extract_invoices(result, extractor, settings.llm_max_chars_per_call)
        except Exception as e:  # corrupted file etc.
            error = f"{type(e).__name__}: {e}"
        elapsed = time.perf_counter() - start

        if item["expect_failure"]:
            ok = error is not None
            expected_failures_ok += ok
            per_file.append({"file": item["file"], "expected_failure": True, "handled": ok, "error": error})
            continue

        if error or (item["invoices"] and not preds):
            failures += 1
        else:
            successes += 1
        doc_times.append(elapsed)
        if pages:
            page_times.append(elapsed / pages)

        # Match predictions to labels by invoice number, then by total.
        unmatched = list(preds)
        file_fields = {}
        for truth in item["invoices"]:
            total_invoices += 1
            match = next((p for p in unmatched if p.invoice.invoice_number and
                          _norm_text(p.invoice.invoice_number) == _norm_text(truth["invoice_number"])), None)
            if match is None:
                match = next((p for p in unmatched if truth["total"] is not None and p.invoice.total is not None
                              and Decimal(truth["total"]) == p.invoice.total), None)
            if match is None:
                for f in FIELDS:
                    field_hits[f].append(False)
                    kind_field_hits[item["kind"]].append(False)
                line_hits.extend([False] * len(truth["line_items"]))
                if truth.get("expected_issue"):
                    issue_expected += 1
                continue
            unmatched.remove(match)
            found_invoices += 1
            inv = match.invoice
            for f in FIELDS:
                ok = field_equal(f, getattr(inv, f), truth[f])
                field_hits[f].append(ok)
                kind_field_hits[item["kind"]].append(ok)
                file_fields[f] = ok
            pred_amounts = [Decimal(li["amount"]) for li in inv.line_items if li.get("amount")]
            for li in truth["line_items"]:
                hit = Decimal(li["amount"]) in pred_amounts
                if hit:
                    pred_amounts.remove(Decimal(li["amount"]))
                line_hits.append(hit)

            key = dedupe_key(inv)
            dupes = ["earlier file"] if key and key in seen_keys and item["kind"] != "xlsx" else []
            if key and item["kind"] != "xlsx":
                seen_keys.add(key)
            issues = validate(inv, duplicate_of=dupes)
            if truth.get("expected_issue"):
                issue_expected += 1
                issue_caught += any(i.code == truth["expected_issue"] for i in issues)

        per_file.append({"file": item["file"], "kind": item["kind"], "seconds": round(elapsed, 3), "pages": pages,
                         "predicted": len(preds), "labeled": len(item["invoices"]), "error": error,
                         "fields": file_fields})

    all_hits = [h for hs in field_hits.values() for h in hs]
    n_docs = successes + failures
    n_corrupt = sum(1 for i in labels if i["expect_failure"])
    metrics = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "extractor": extractor.name,
        "dataset": dataset.name,
        "documents": n_docs,
        "document_success_rate": round(successes / n_docs, 4) if n_docs else 0,
        "document_failure_rate": round(failures / n_docs, 4) if n_docs else 0,
        "corrupted_files_handled": f"{expected_failures_ok}/{n_corrupt}",
        "invoice_recall": round(found_invoices / total_invoices, 4) if total_invoices else 0,
        "field_accuracy_overall": round(sum(all_hits) / len(all_hits), 4) if all_hits else 0,
        "field_accuracy": {f: round(sum(h) / len(h), 4) for f, h in field_hits.items()},
        "field_accuracy_by_kind": {k: round(sum(h) / len(h), 4) for k, h in kind_field_hits.items()},
        "line_item_recall": round(sum(line_hits) / len(line_hits), 4) if line_hits else 0,
        "validation_recall": f"{issue_caught}/{issue_expected}",
        "seconds_per_document": {"p50": round(pct(doc_times, 0.5), 3), "p95": round(pct(doc_times, 0.95), 3),
                                 "mean": round(statistics.mean(doc_times), 3) if doc_times else 0},
        "seconds_per_page": {"p50": round(pct(page_times, 0.5), 3), "p95": round(pct(page_times, 0.95), 3)},
    }

    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # report.md / report-heldout.md for the heuristic; report-openai.md / report-heldout-openai.md for an LLM.
    suffix = "" if dataset.resolve() == DATASET.resolve() else f"-{dataset.name}"
    if settings.llm_provider != "heuristic":
        suffix += f"-{settings.llm_provider}"
    (RESULTS / f"{stamp}{suffix}.json").write_text(json.dumps({"metrics": metrics, "files": per_file}, indent=2))
    (RESULTS / f"report{suffix}.md").write_text(render_report(metrics, per_file))
    print(json.dumps(metrics, indent=2))


def render_report(m: dict, files: list[dict]) -> str:
    rows = "\n".join(f"| {f} | {v:.1%} |" for f, v in m["field_accuracy"].items())
    kinds = "\n".join(f"| {k} | {v:.1%} |" for k, v in m["field_accuracy_by_kind"].items())
    fails = "\n".join(f"- `{f['file']}`: {f.get('error') or 'no invoice extracted'}"
                      for f in files if not f.get("expected_failure") and (f.get("error") or not f.get("predicted")))
    return f"""# Evaluation report

Run at {m['run_at']} with extractor `{m['extractor']}` on {m['documents']} labeled documents from `{m['dataset']}`
(plus {m['corrupted_files_handled'].split('/')[1]} deliberately corrupted files).

## Summary

| Metric | Value |
|---|---|
| Document success rate | {m['document_success_rate']:.1%} |
| Document failure rate | {m['document_failure_rate']:.1%} |
| Corrupted files rejected cleanly | {m['corrupted_files_handled']} |
| Invoice recall | {m['invoice_recall']:.1%} |
| Field accuracy (all fields) | {m['field_accuracy_overall']:.1%} |
| Line-item recall | {m['line_item_recall']:.1%} |
| Injected errors flagged by validation | {m['validation_recall']} |
| Seconds per document (p50 / p95) | {m['seconds_per_document']['p50']} / {m['seconds_per_document']['p95']} |
| Seconds per page (p50 / p95) | {m['seconds_per_page']['p50']} / {m['seconds_per_page']['p95']} |

## Field accuracy

| Field | Accuracy |
|---|---|
{rows}

## Field accuracy by document kind

| Kind | Accuracy |
|---|---|
{kinds}

## Failures

{fails or '- none'}
"""


if __name__ == "__main__":
    main()

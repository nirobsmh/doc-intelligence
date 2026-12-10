"""Build the labeled evaluation dataset: eval/dataset/{files..., labels.json}.

    uv run python -m eval.generate_dataset --n 40 --seed 7
    uv run python -m eval.generate_dataset --seed 2027 --out eval/heldout   # held-out set, never tuned on
    uv run python -m eval.generate_dataset --unseen --seed 99 --out eval/unseen   # layouts never tuned on
"""

import argparse
import json
import random
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from eval import synth

OUT = Path(__file__).parent / "dataset"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="base number of invoices")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=OUT, help="output directory")
    ap.add_argument("--unseen", action="store_true", help="use the alternative layouts in synth.ALT_LAYOUTS")
    args = ap.parse_args()
    out: Path = args.out

    rng = random.Random(args.seed)
    out.mkdir(parents=True, exist_ok=True)
    labels: list[dict] = []
    counter = iter(range(1, 10**6))

    def add(name: str, data: bytes, invoices: list[synth.TruthInvoice], kind: str, expect_failure: bool = False) -> None:
        (out / name).write_bytes(data)
        labels.append({"file": name, "kind": kind, "expect_failure": expect_failure,
                       "invoices": [synth.truth_dict(i) for i in invoices]})

    if args.unseen:
        build_unseen(args.n, rng, counter, add)
        (out / "labels.json").write_text(json.dumps(labels, indent=2))
        print(f"Wrote {len(labels)} files to {out}")
        return

    for i in range(args.n):
        inv = synth.make_invoice(rng, next(counter))
        variant = i % 5
        if variant == 0:
            add(f"digital_{i:03d}.pdf", synth.pdf_bytes([inv], date_style=i), [inv], "pdf_digital")
        elif variant == 1:
            img = synth.degrade(synth.rasterize(synth.pdf_bytes([inv], date_style=i))[0], rng, "good")
            add(f"scan_good_{i:03d}.pdf", synth.scanned_pdf_bytes([img]), [inv], "pdf_scanned")
        elif variant == 2:
            img = synth.degrade(synth.rasterize(synth.pdf_bytes([inv], date_style=i))[0], rng, "poor")
            add(f"photo_poor_{i:03d}.jpg", synth.image_bytes(img, "JPEG"), [inv], "image_poor")
        elif variant == 3:
            img = synth.degrade(synth.rasterize(synth.pdf_bytes([inv]), dpi=200)[0], rng, "good")
            fmt, ext = (("PNG", "png"), ("TIFF", "tiff"))[i % 2]
            add(f"image_{i:03d}.{ext}", synth.image_bytes(img, fmt), [inv], "image_good")
        else:
            # Injected arithmetic error: printed total disagrees with subtotal + tax.
            bad = replace(inv, total=str(Decimal(inv.total) + Decimal("10.00")), expected_issue="total_mismatch")
            add(f"bad_total_{i:03d}.pdf", synth.pdf_bytes([bad]), [bad], "pdf_digital")

    # Multi-invoice PDF (batch of 6), one invoice missing its number.
    batch = [synth.make_invoice(rng, next(counter)) for _ in range(6)]
    add("batch_6_invoices.pdf", synth.pdf_bytes(batch), batch, "pdf_multi")

    # Missing required field.
    inv = synth.make_invoice(rng, next(counter))
    missing = replace(inv, total=None, expected_issue="missing_field")
    add("missing_total.pdf", synth.pdf_bytes([inv], missing=("total",)), [missing], "pdf_digital")

    # Duplicate of an earlier invoice (same supplier + number) in a different file.
    dup_src = batch[0]
    add("duplicate_of_batch.pdf", synth.pdf_bytes([dup_src]),
        [replace(dup_src, expected_issue="duplicate_invoice")], "pdf_digital")

    # Spreadsheets: ledger of the batch invoices (for PDF<->Excel cross-verification) + CSV variants.
    ledger = [synth.make_invoice(rng, next(counter)) for _ in range(8)]
    add("ledger.xlsx", synth.xlsx_bytes({"Q1": ledger[:4], "Q2": ledger[4:]}), ledger, "xlsx")
    add("batch_ledger.xlsx", synth.xlsx_bytes({"Batch": batch}, title_rows=0), batch, "xlsx")
    csv_invs = [synth.make_invoice(rng, next(counter)) for _ in range(5)]
    add("ledger_semicolon_latin1.csv", synth.csv_bytes(csv_invs, sep=";", encoding="latin-1"), csv_invs, "csv")

    # Corrupted inputs: must fail cleanly with an error, never crash the worker.
    good = synth.pdf_bytes([synth.make_invoice(rng, next(counter))])
    add("corrupted_truncated.pdf", good[: len(good) // 3], [], "corrupt", expect_failure=True)
    add("corrupted_garbage.xlsx", b"PK\x03\x04" + bytes(rng.getrandbits(8) for _ in range(2048)), [], "corrupt",
        expect_failure=True)

    (out / "labels.json").write_text(json.dumps(labels, indent=2))
    print(f"Wrote {len(labels)} files to {out}")


def build_unseen(n: int, rng: random.Random, counter, add) -> None:
    """Each of the 3 alternative layouts as a digital PDF, a good scan, a poor phone photo and a bad-total PDF."""
    for i in range(n):
        inv = synth.make_alt_invoice(rng, next(counter))
        layout = synth.ALT_LAYOUTS[i % len(synth.ALT_LAYOUTS)]
        variant = i % 4
        if variant == 0:
            add(f"{layout}_digital_{i:03d}.pdf", synth.alt_pdf_bytes([inv], layout), [inv], "pdf_digital")
        elif variant == 1:
            img = synth.degrade(synth.rasterize(synth.alt_pdf_bytes([inv], layout))[0], rng, "good")
            add(f"{layout}_scan_{i:03d}.pdf", synth.scanned_pdf_bytes([img]), [inv], "pdf_scanned")
        elif variant == 2:
            img = synth.degrade(synth.rasterize(synth.alt_pdf_bytes([inv], layout))[0], rng, "poor")
            add(f"{layout}_photo_poor_{i:03d}.jpg", synth.image_bytes(img, "JPEG"), [inv], "image_poor")
        else:
            bad = replace(inv, total=str(Decimal(inv.total) + Decimal("10.00")), expected_issue="total_mismatch")
            add(f"{layout}_bad_total_{i:03d}.pdf", synth.alt_pdf_bytes([bad], layout), [bad], "pdf_digital")


if __name__ == "__main__":
    main()

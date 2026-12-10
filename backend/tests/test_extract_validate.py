"""AI extraction (mocked + optional live), normalization, grounding, and validation rules."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.pipeline import extract as extract_mod
from app.pipeline.extract import AnthropicExtractor, HeuristicExtractor, OpenAIExtractor
from app.pipeline.normalize import NormalizedInvoice, normalize, parse_amount, parse_date
from app.pipeline.pdf import ingest_pdf
from app.pipeline.validate import dedupe_key, needs_review, validate
from app.schemas import ExtractionBatch, InvoiceExtraction
from eval import synth

# ---------- normalization ----------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1,234.50", "1234.50"),
        ("$ 1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("Tk 12,000", "12000.00"),
        ("(45.00)", "-45.00"),
        (99.9, "99.90"),
        ("0", "0.00"),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


def test_parse_amount_rejects_text():
    with pytest.raises(ValueError):
        parse_amount("N/A")


def test_parse_date_formats():
    assert parse_date("2025-03-04") == date(2025, 3, 4)
    assert parse_date("04/03/2025") == date(2025, 3, 4)  # day-first (BD / UK convention)
    assert parse_date("March 4, 2025") == date(2025, 3, 4)


def test_grounding_flags_invented_values():
    source = "Invoice No: INV-1\nSupplier: Acme Ltd\nTotal: 100.00"
    inv = normalize({"invoice_number": "INV-1", "supplier_name": "Globex Corp", "total": "100.00"}, source,
                    {"invoice_number": "high", "supplier_name": "high", "total": "high"})
    assert inv.ungrounded == ["supplier_name"]
    assert inv.field_confidence["supplier_name"] == "low"
    assert inv.field_confidence["total"] == "high"


def test_unparseable_amount_is_recorded_not_guessed():
    inv = normalize({"total": "about a hundred"}, "about a hundred", {})
    assert inv.total is None and "total" in inv.parse_errors


# ---------- heuristic extractor on real PDF text ----------


def test_heuristic_extracts_digital_invoice(invoice, digital_pdf):
    pages, _ = ingest_pdf(digital_pdf)
    [ext] = HeuristicExtractor().extract(pages[0].text)
    inv = normalize(ext.model_dump(), pages[0].text)
    assert inv.invoice_number == invoice.invoice_number
    assert inv.total == Decimal(invoice.total)
    assert inv.subtotal == Decimal(invoice.subtotal)
    assert inv.invoice_date == date.fromisoformat(invoice.invoice_date)
    assert len(inv.line_items) == len(invoice.line_items)


def test_heuristic_returns_nothing_for_non_invoice():
    assert HeuristicExtractor().extract("Meeting notes: discuss the roadmap.") == []


# ---------- Anthropic extractor (mocked client) ----------


def _fake_client(response):
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        return response

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse))), calls


def _extractor_with(response):
    ext = AnthropicExtractor.__new__(AnthropicExtractor)
    ext.model, ext.name = "claude-opus-5-5", "anthropic:test"
    ext.client, calls = _fake_client(response)
    return ext, calls


def test_anthropic_extractor_returns_parsed_invoices():
    parsed = ExtractionBatch(invoices=[InvoiceExtraction(
        invoice_number="INV-9", invoice_date="2025-01-02", supplier_name="Acme", customer_name=None,
        subtotal="10.00", tax="1.00", total="11.00", currency="USD", line_items=[], evidence=[], notes=None)])
    ext, calls = _extractor_with(SimpleNamespace(stop_reason="end_turn", parsed_output=parsed, stop_details=None))
    out = ext.extract("Invoice INV-9 ...", images=[b"\x89PNG fake"])
    assert out[0].invoice_number == "INV-9"
    sent = calls[0]
    assert sent["output_format"] is ExtractionBatch
    assert sent["fallbacks"] == "default"
    assert sent["messages"][0]["content"][0]["type"] == "image"  # low-confidence page sent as image
    assert "Never invent" in sent["system"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_anthropic_extractor_raises_on_bad_stop(stop):
    ext, _ = _extractor_with(SimpleNamespace(stop_reason=stop, parsed_output=None, stop_details=None))
    with pytest.raises(RuntimeError):
        ext.extract("text")


def test_get_extractor_falls_back_without_key(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "anthropic")

    def boom():
        raise RuntimeError("no key")

    monkeypatch.setattr(extract_mod, "AnthropicExtractor", boom)
    assert isinstance(extract_mod.get_extractor(), HeuristicExtractor)


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_get_extractor_falls_back_with_real_sdk_and_no_key(monkeypatch, provider):
    """The default .env.example has a provider set but no key: jobs must not all fail."""
    from app.config import get_settings

    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent")  # no saved CLI sign-in profile
    monkeypatch.setattr(get_settings(), "llm_provider", provider)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    assert isinstance(extract_mod.get_extractor(), HeuristicExtractor)


# ---------- OpenAI extractor (mocked client) ----------


def _openai_extractor_with(message, finish_reason="stop", effort="low"):
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)])

    ext = OpenAIExtractor.__new__(OpenAIExtractor)
    ext.model, ext.name, ext.reasoning_effort = "gpt-test", "openai:test", effort
    ext.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)))
    return ext, calls


def test_openai_extractor_returns_parsed_invoices():
    parsed = ExtractionBatch(invoices=[InvoiceExtraction(
        invoice_number="INV-7", invoice_date=None, supplier_name="Acme", customer_name=None,
        subtotal=None, tax=None, total="5.00", currency="BDT", line_items=[], evidence=[], notes=None)])
    ext, calls = _openai_extractor_with(SimpleNamespace(parsed=parsed, refusal=None))
    out = ext.extract("Invoice INV-7 ...", images=[b"\x89PNG fake"])
    assert out[0].invoice_number == "INV-7"
    sent = calls[0]
    assert sent["response_format"] is ExtractionBatch
    assert sent["reasoning_effort"] == "low"
    assert sent["messages"][0] == {"role": "system", "content": extract_mod.SYSTEM_PROMPT}
    user = sent["messages"][1]["content"]
    assert user[0]["image_url"]["url"].startswith("data:image/png;base64,")  # low-confidence page sent as image


def test_openai_extractor_omits_effort_when_unset():
    parsed = ExtractionBatch(invoices=[])
    ext, calls = _openai_extractor_with(SimpleNamespace(parsed=parsed, refusal=None), effort="")
    assert ext.extract("no invoice here") == []
    assert "reasoning_effort" not in calls[0]


@pytest.mark.parametrize("message,finish", [
    (SimpleNamespace(parsed=None, refusal="I can't help with that"), "stop"),
    (SimpleNamespace(parsed=None, refusal=None), "length"),
    (SimpleNamespace(parsed=None, refusal=None), "stop"),
])
def test_openai_extractor_raises_on_bad_output(message, finish):
    ext, _ = _openai_extractor_with(message, finish_reason=finish)
    with pytest.raises(RuntimeError):
        ext.extract("text")


def test_get_extractor_selects_openai(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(get_settings(), "openai_api_key", "sk-test-not-real")
    ext = extract_mod.get_extractor()
    assert isinstance(ext, OpenAIExtractor) and ext.name.startswith("openai:")


def test_get_extractor_openai_falls_back_without_key(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "openai")

    def boom():
        raise RuntimeError("no key")

    monkeypatch.setattr(extract_mod, "OpenAIExtractor", boom)
    assert isinstance(extract_mod.get_extractor(), HeuristicExtractor)


@pytest.mark.live_llm
@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not set")
def test_live_claude_extraction(invoice, digital_pdf):
    pages, _ = ingest_pdf(digital_pdf)
    [ext] = AnthropicExtractor().extract(pages[0].text)
    inv = normalize(ext.model_dump(), pages[0].text)
    assert inv.invoice_number == invoice.invoice_number
    assert inv.total == Decimal(invoice.total)
    assert not inv.ungrounded


# ---------- validation ----------


def _clean() -> NormalizedInvoice:
    return NormalizedInvoice(
        invoice_number="INV-1", invoice_date=date(2025, 5, 1), supplier_name="Acme", customer_name="Bob",
        subtotal=Decimal("100.00"), tax=Decimal("15.00"), total=Decimal("115.00"), currency="USD",
        line_items=[{"description": "a", "quantity": "2", "unit_price": "25.00", "amount": "50.00"},
                    {"description": "b", "quantity": "1", "unit_price": "50.00", "amount": "50.00"}],
        field_confidence={"total": "high"},
    )


def test_clean_invoice_passes():
    issues = validate(_clean())
    assert issues == [] and not needs_review(issues)


def test_total_mismatch():
    inv = _clean()
    inv.total = Decimal("120.00")
    codes = {i.code for i in validate(inv)}
    assert "total_mismatch" in codes


def test_rounding_within_tolerance_is_ok():
    inv = _clean()
    inv.total = Decimal("115.01")
    assert "total_mismatch" not in {i.code for i in validate(inv)}


def test_line_items_sum_and_line_math():
    inv = _clean()
    inv.line_items[0]["amount"] = "60.00"  # 2 x 25 != 60, and lines now sum to 110
    codes = {i.code for i in validate(inv)}
    assert {"line_item_mismatch", "line_items_sum_mismatch"} <= codes


def test_missing_required_fields_need_review():
    inv = _clean()
    inv.invoice_number = None
    inv.total = None
    issues = validate(inv)
    assert {(i.code, i.field) for i in issues} >= {("missing_field", "invoice_number"), ("missing_field", "total")}
    assert needs_review(issues)


def test_invalid_numeric_value():
    inv = _clean()
    inv.tax = None
    inv.parse_errors = {"tax": "fifteen"}
    assert ("invalid_value", "tax") in {(i.code, i.field) for i in validate(inv)}


def test_duplicate_flag_and_key():
    inv = _clean()
    assert dedupe_key(inv) == "acme|inv1"
    issues = validate(inv, duplicate_of=["other.pdf (page 1)"])
    assert any(i.code == "duplicate_invoice" for i in issues) and needs_review(issues)


def test_future_date_warning():
    inv = _clean()
    inv.invoice_date = date(2999, 1, 1)
    assert "future_date" in {i.code for i in validate(inv)}


def test_end_to_end_bad_total_pdf_is_flagged(rng):
    from dataclasses import replace

    inv = synth.make_invoice(rng, 7)
    bad = replace(inv, total=str(Decimal(inv.total) + 10))
    pages, _ = ingest_pdf(synth.pdf_bytes([bad]))
    [ext] = HeuristicExtractor().extract(pages[0].text)
    issues = validate(normalize(ext.model_dump(), pages[0].text))
    assert "total_mismatch" in {i.code for i in issues}


# ---------------- OCR-noise tolerance in the heuristic extractor ----------------

OCR_NOISY = """Bengal Tech Solutions INVOICE
House 12, Road 5, Ohanmondi, Ohaka 1205 Invoice No: INV-2026-00003
Oate: January 17, 2026
Bilt To: Summit Construction
Cunency: BOT
Toner cartridge 10 70.27 702.70
Subdtotat: Th 702.70
Tax: , $35.14
Totat: $737.84
"""


def test_heuristic_tolerates_ocr_garbled_labels():
    inv = HeuristicExtractor().extract(OCR_NOISY)[0]
    assert inv.supplier_name == "Bengal Tech Solutions"  # "INVOICE" title stripped
    assert inv.customer_name == "Summit Construction"
    assert inv.invoice_date == "January 17, 2026"
    assert inv.currency == "BDT"  # labelled code snapped from "BOT", beats the stray "$"
    assert parse_amount(inv.subtotal) == Decimal("702.70")
    assert parse_amount(inv.tax) == Decimal("35.14")
    assert parse_amount(inv.total) == Decimal("737.84")


def test_label_fix_does_not_rewrite_unrelated_labels():
    text = "Rate: 5%\nNote: paid\nDue Date: 2026-01-01\nTotal: 10.00"
    assert extract_mod._fix_ocr_labels(text) == text


def test_currency_snap_rejects_unknown_codes():
    assert extract_mod._snap_currency("BOT") == "BDT"
    assert extract_mod._snap_currency("USO") == "USD"
    assert extract_mod._snap_currency("XYZ") is None


@pytest.mark.live_llm
@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY not set")
def test_live_openai_extraction(invoice, digital_pdf):
    pages, _ = ingest_pdf(digital_pdf)
    [ext] = OpenAIExtractor().extract(pages[0].text)
    inv = normalize(ext.model_dump(), pages[0].text)
    assert inv.invoice_number == invoice.invoice_number
    assert inv.total == Decimal(invoice.total)

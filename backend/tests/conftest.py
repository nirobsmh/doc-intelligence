import os
import random
import shutil

# Settings are cached, so configure the environment before anything imports app.config.
os.environ.setdefault("LLM_PROVIDER", "heuristic")
os.environ["EMBEDDINGS_PROVIDER"] = "fake"
os.environ["INLINE_JOBS"] = "true"
os.environ["API_KEY"] = "test-key"
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import pytest  # noqa: E402

from eval import synth  # noqa: E402

HAS_TESSERACT = shutil.which("tesseract") is not None
requires_tesseract = pytest.mark.skipif(not HAS_TESSERACT, reason="tesseract binary not installed")


@pytest.fixture
def rng() -> random.Random:
    return random.Random(42)


@pytest.fixture
def invoice(rng) -> synth.TruthInvoice:
    return synth.make_invoice(rng, 1)


@pytest.fixture
def digital_pdf(invoice) -> bytes:
    return synth.pdf_bytes([invoice])


@pytest.fixture(autouse=True)
def _storage(tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "storage_dir", tmp_path / "uploads")

"""API endpoint tests against a real Postgres (pgvector).

    docker compose up -d postgres
    TEST_DATABASE_URL=postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test uv run pytest -m db

Jobs run inline (INLINE_JOBS=true), the extractor is heuristic and embeddings are fake, so no
external services are needed besides Postgres.
"""

import os

import pytest

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"),
]

from eval import synth  # noqa: E402

H = {"X-API-Key": "test-key"}


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text

    url = os.environ["TEST_DATABASE_URL"]
    admin = create_engine(url.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    db_name = url.rsplit("/", 1)[1]
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{db_name}"'))
    admin.dispose()

    from app.main import app

    with TestClient(app) as c:
        yield c


def upload(client, *files):
    return client.post("/api/documents", headers=H, files=[("files", f) for f in files])


def test_requires_api_key(client):
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"X-API-Key": "wrong"}).status_code == 401


def test_rejects_unsupported_file(client):
    r = upload(client, ("evil.exe", b"MZ\x90\x00", "application/octet-stream"))
    assert r.status_code == 415


def test_full_flow_upload_process_correct_search(client, rng):
    inv = synth.make_invoice(rng, 101)
    r = upload(client, ("inv.pdf", synth.pdf_bytes([inv]), "application/pdf"),
               ("ledger.xlsx", synth.xlsx_bytes({"Sheet": [inv]}), "application/octet-stream"))
    assert r.status_code == 202, r.text
    pdf_id, xlsx_id = [d["id"] for d in r.json()]

    status = client.get(f"/api/documents/{pdf_id}/status", headers=H).json()
    assert status["status"] in ("completed", "needs_review")
    assert status["progress"] == 1.0

    detail = client.get(f"/api/documents/{pdf_id}", headers=H).json()
    assert detail["invoice_count"] == 1
    invoice = detail["invoices"][0]
    assert invoice["invoice_number"] == inv.invoice_number
    assert any(e["stage"] == "ingest" for e in detail["events"])

    results = client.get(f"/api/documents/{pdf_id}/results", headers=H).json()
    assert results["invoices"][0]["total"] == inv.total

    # Same invoice in PDF and Excel -> reconcile pairs them, and the ledger row is not a "duplicate".
    rec = client.post("/api/reconcile", headers=H,
                      json={"left_document_id": pdf_id, "right_document_id": xlsx_id}).json()
    assert rec["matched"] + rec["mismatched"] == 1
    ledger = client.get(f"/api/documents/{xlsx_id}", headers=H).json()
    assert not any(i["code"] == "duplicate_invoice" for i in ledger["invoices"][0]["issues"])

    # Manual correction is audited and re-validated.
    r = client.patch(f"/api/invoices/{invoice['id']}", headers=H, json={"total": "1.00", "corrected_by": "tester"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == "1.00" and body["version"] == 2
    assert body["corrections"][0]["field"] == "total"
    assert any(i["code"] == "total_mismatch" for i in body["issues"]) and body["needs_review"]

    # Keyword filtering and search.
    listed = client.get("/api/documents", headers=H, params={"invoice_number": inv.invoice_number}).json()
    assert {d["id"] for d in listed} >= {pdf_id}
    for mode in ("keyword", "semantic", "hybrid"):
        hits = client.get("/api/search", headers=H, params={"q": inv.supplier_name, "mode": mode}).json()
        assert any(h["document_id"] == pdf_id for h in hits), mode


def test_corrupted_file_fails_cleanly_and_can_be_reprocessed(client, digital_pdf):
    r = upload(client, ("broken.pdf", b"%PDF-1.7\n" + b"\x00" * 64, "application/pdf"))
    doc_id = r.json()[0]["id"]
    status = client.get(f"/api/documents/{doc_id}/status", headers=H).json()
    assert status["status"] == "failed" and status["error"]

    again = client.post("/api/jobs/reprocess-failed", headers=H).json()
    assert doc_id in again["requeued"]
    status = client.get(f"/api/documents/{doc_id}/status", headers=H).json()
    assert status["status"] == "failed" and status["attempts"] == 2


def test_duplicate_upload_is_flagged(client, rng):
    inv = synth.make_invoice(rng, 202)
    pdf = synth.pdf_bytes([inv])
    upload(client, ("first.pdf", pdf, "application/pdf"))
    second = upload(client, ("second.pdf", pdf, "application/pdf")).json()[0]["id"]
    detail = client.get(f"/api/documents/{second}", headers=H).json()
    codes = {i["code"] for i in detail["invoices"][0]["issues"]}
    assert "duplicate_invoice" in codes and detail["status"] == "needs_review"

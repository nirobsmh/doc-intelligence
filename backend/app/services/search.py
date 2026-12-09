"""Keyword (Postgres full-text) and semantic (pgvector cosine) search, plus a hybrid of both."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.pipeline.embed import get_embedder
from app.schemas import SearchHit


def keyword_search(db: Session, q: str, limit: int = 20) -> list[SearchHit]:
    query = func.websearch_to_tsquery("english", q)
    rank = func.ts_rank_cd(Document.tsv, query)
    snippet = func.ts_headline(
        "english", func.coalesce(Document.text, ""), query,
        "MaxWords=30, MinWords=10, StartSel=<mark>, StopSel=</mark>",
    )
    rows = db.execute(
        select(Document.id, Document.filename, snippet, rank)
        .where(Document.tsv.op("@@")(query))
        .order_by(rank.desc())
        .limit(limit)
    ).all()
    return [SearchHit(document_id=r[0], filename=r[1], snippet=r[2], score=float(r[3])) for r in rows]


def semantic_search(db: Session, q: str, limit: int = 20) -> list[SearchHit]:
    vec = get_embedder().embed([q])[0]
    distance = Chunk.embedding.cosine_distance(vec)
    rows = db.execute(
        select(Chunk.document_id, Document.filename, Chunk.content, distance, Chunk.invoice_id, Chunk.page_number)
        .join(Document, Document.id == Chunk.document_id)
        .order_by(distance)
        .limit(limit * 3)
    ).all()
    hits: dict = {}
    for doc_id, fn, content, dist, inv_id, page in rows:
        if doc_id in hits:  # one hit per document, best chunk wins
            continue
        hits[doc_id] = SearchHit(
            document_id=doc_id, filename=fn, invoice_id=inv_id, snippet=content[:300],
            score=round(1 - float(dist), 4), page_number=page,
        )
    return list(hits.values())[:limit]


def hybrid_search(db: Session, q: str, limit: int = 20) -> list[SearchHit]:
    """Reciprocal-rank fusion of keyword and semantic results."""
    k = 60
    scores: dict = {}
    best: dict = {}
    for results in (keyword_search(db, q, limit * 2), semantic_search(db, q, limit * 2)):
        for rank, hit in enumerate(results):
            scores[hit.document_id] = scores.get(hit.document_id, 0.0) + 1 / (k + rank + 1)
            best.setdefault(hit.document_id, hit)
    ordered = sorted(scores, key=scores.get, reverse=True)[:limit]
    return [best[d].model_copy(update={"score": round(scores[d], 5)}) for d in ordered]

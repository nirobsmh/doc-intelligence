from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import SearchHit
from app.services.search import hybrid_search, keyword_search, semantic_search

router = APIRouter(tags=["search"])


@router.get("/search", response_model=list[SearchHit])
def search(
    q: str = Query(..., min_length=2, max_length=500),
    mode: Literal["keyword", "semantic", "hybrid"] = "hybrid",
    limit: int = Query(20, le=100),
    db: Session = Depends(get_db),
):
    if mode == "keyword":
        return keyword_search(db, q, limit)
    if mode == "semantic":
        return semantic_search(db, q, limit)
    return hybrid_search(db, q, limit)

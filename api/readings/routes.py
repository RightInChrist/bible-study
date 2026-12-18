"""HTTP route for the Compare tab's readings list."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.admin.schemas import ErrorResponse
from api.deps import db_connection
from api.readings.schemas import SentenceReadingsResponse
from api.readings.service import get_sentence_readings


router = APIRouter(prefix="/api/v1/sentences", tags=["readings"])


@router.get(
    "/{sentence_id}/readings",
    response_model=SentenceReadingsResponse,
    responses={404: {"model": ErrorResponse}},
)
def sentence_readings_route(
    sentence_id: str,
    recipe_id: list[str] | None = Query(default=None),
    model: list[str] | None = Query(default=None),
    listener: list[str] | None = Query(default=None),
    conn=Depends(db_connection),
) -> SentenceReadingsResponse:
    return get_sentence_readings(
        conn,
        sentence_id,
        recipe_ids=recipe_id,
        models=model,
        listeners=listener,
    )

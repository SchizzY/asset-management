"""/stats and /events. HTTP only: the work is in controllers/stats.py."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers import stats as controller
from app.db.session import get_unscoped_session
from app.schemas import EventIn, StatsOut

router = APIRouter()


@router.post("/events", status_code=status.HTTP_204_NO_CONTENT)
async def post_event(event: EventIn) -> Response:
    """A questionnaire step reported by the browser. Always 204 once valid: a write
    that fails is logged and dropped, never reported back."""
    return await controller.record_event(event)


@router.get("/stats", dependencies=[Depends(controller.require_stats_access)])
async def get_stats(
    days: int | None = Query(None, ge=1, le=3650),
    session: AsyncSession = Depends(get_unscoped_session),
) -> StatsOut:
    """Counts over the last `days` days, or all time when it's left out."""
    return await controller.get_stats(days, session)

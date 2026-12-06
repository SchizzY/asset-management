"""What /stats and /events do: who may see the stats, the counts, and storing a
questionnaire step reported by the browser."""

import hmac
from datetime import UTC, datetime, timedelta

from fastapi import Header, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.core.auth import current_admin
from app.db.session import deadline
from app.schemas import EventIn, StatsOut
from app.services import events, stats


async def require_stats_access(
    authorization: str = Header(""), x_stats_token: str = Header("")
) -> None:
    """/stats is for admins (an admin token, see auth.current_admin) or, as a
    fallback, whoever holds STATS_TOKEN. On top of the X-API-Key every route needs.

    With an Authorization header, only a valid admin token gets in (403 otherwise).
    Without one: off (404) unless STATS_TOKEN is set; a missing or wrong token is a 403.
    """
    if authorization:
        await current_admin(authorization)
        return
    if not config.STATS_TOKEN:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if not hmac.compare_digest(x_stats_token.encode(), config.STATS_TOKEN.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wrong or missing stats token.")


async def get_stats(days: int | None, session: AsyncSession) -> StatsOut:
    now = datetime.now(UTC)
    async with deadline():
        counts = await stats.compute(session, now - timedelta(days=days) if days else None)
    return StatsOut.model_validate({**counts, "days": days, "generated_at": now})


async def record_event(event: EventIn) -> Response:
    data = {"part": event.part} if event.part else {}
    await events.record(event.type, visit_id=event.visit_id, **data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

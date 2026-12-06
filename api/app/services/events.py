"""The event log behind the /stats page: what happened, never who or what they answered.

Each event is a type from TYPES plus a few codes (a profile, a limit code, a part
letter, an HTTP status, ...). Answers, notes and anything personal are never
recorded. The table is insert-only (migration 0005).

Never recorded either: who it was (user id, email) or which assessment it was
about. With accounts, an assessment id would tie an event back to a customer, and
after their account is deleted, to their still-readable portfolio. The
assessment_id column stays (the table is insert-only) but is no longer written.

Logging must never break or slow the app, so record():
- runs after the response has been sent (routes hand it to FastAPI's background
  tasks), so the customer never waits for it and the 6 s request deadline is untouched;
- uses its own short-lived session and a 2 s limit, separate from the request's;
- never raises: a failed write is logged at warning and dropped.
"""

import asyncio
import logging
import uuid

from app.db import session as db
from app.db.models import Event

log = logging.getLogger("asset-management.events")

# Keep in step with the CHECK in migration 0005 (a test compares them).
BROWSER_TYPES = frozenset({"questionnaire_started", "step_completed", "review_opened"})
SERVER_TYPES = frozenset({
    "submitted",  # profile, binding_limit
    "submit_failed",  # status
    "summary_shown",
    "summary_rejected",  # reason (a category, never the text)
    "summary_unavailable",
    "market_data",  # source: live | snapshot | mixed | unavailable
})
TYPES = BROWSER_TYPES | SERVER_TYPES

TIMEOUT_S = 2.0

Code = str | int | None


def parse_visit_id(value: str | None) -> uuid.UUID | None:
    """The X-Visit-Id header as a uuid, or None if missing or not a uuid."""
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


async def _insert(row: Event) -> None:
    async with db.SessionLocal() as session:
        session.add(row)
        await session.commit()


async def record(
    kind: str,
    *,
    visit_id: uuid.UUID | None = None,
    **data: Code,
) -> None:
    """Store one event. Never raises; a failure is logged at warning and dropped."""
    if kind not in TYPES or not all(isinstance(v, Code) for v in data.values()):
        log.warning("event not recorded: unknown type or non-code data (%s)", kind[:40])
        return
    row = Event(type=kind, visit_id=visit_id, data=data)
    try:
        async with asyncio.timeout(TIMEOUT_S):
            await _insert(row)
    except Exception as e:  # noqa: BLE001 - logging must never break the app
        # The type only: the message can carry connection details.
        log.warning("event %s not recorded (%s)", kind, type(e).__name__)


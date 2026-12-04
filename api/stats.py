"""Counts for the /stats page, from the events table. Aggregate SQL only.

The funnel counts distinct visits (the browser's visit id) at each step, so a
person clicking Continue twice is still one visit. Everything else counts events.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Funnel steps in order: (label code, event type, part letter or None).
FUNNEL = [
    ("started", "questionnaire_started", None),
    ("part_a", "step_completed", "A"),
    ("part_b", "step_completed", "B"),
    ("part_c", "step_completed", "C"),
    ("review", "review_opened", None),
    ("submitted", "submitted", None),
]

_FUNNEL_SQL = text(
    """
    SELECT type, data->>'part' AS part, count(DISTINCT visit_id) AS n
    FROM events
    WHERE visit_id IS NOT NULL AND created_at >= :since
      AND type IN ('questionnaire_started', 'step_completed', 'review_opened', 'submitted')
    GROUP BY type, data->>'part'
    """
)

# One grouped count per (type, data key); the key is a fixed name from this list.
_BREAKDOWNS = {
    "profiles": ("submitted", "profile"),
    "binding_limits": ("submitted", "binding_limit"),
    "summary_rejections": ("summary_rejected", "reason"),
    "market_data": ("market_data", "source"),
    "submit_failures": ("submit_failed", "status"),
}

_BY_KEY_SQL = text(
    """
    SELECT data->>CAST(:key AS text) AS value, count(*) AS n
    FROM events
    WHERE type = :type AND created_at >= :since
    GROUP BY 1
    ORDER BY n DESC, value
    """
)

_BY_TYPE_SQL = text(
    """
    SELECT type, count(*) AS n
    FROM events
    WHERE created_at >= :since
      AND type IN ('submitted', 'summary_shown', 'summary_rejected', 'summary_unavailable')
    GROUP BY type
    """
)

ALL_TIME = datetime.fromisoformat("1970-01-01T00:00:00+00:00")


def pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def funnel(counts: dict[tuple[str, str | None], int]) -> list[dict[str, Any]]:
    """Each step's visit count, and the share lost since the step before."""
    steps = []
    previous: int | None = None
    for code, kind, part in FUNNEL:
        n = counts.get((kind, part), 0)
        lost = None if previous is None else pct(max(previous - n, 0), previous)
        steps.append({"step": code, "visits": n, "drop_off_pct": lost})
        previous = n
    return steps


def breakdown(rows: list[tuple[str | None, int]]) -> list[dict[str, Any]]:
    total = sum(n for _, n in rows)
    return [{"value": value, "count": n, "pct": pct(n, total)} for value, n in rows]


async def compute(session: AsyncSession, since: datetime | None) -> dict[str, Any]:
    params = {"since": since or ALL_TIME}
    funnel_rows = (await session.execute(_FUNNEL_SQL, params)).all()
    counts = {(kind, part): n for kind, part, n in funnel_rows}

    by_type = dict((await session.execute(_BY_TYPE_SQL, params)).all())
    out: dict[str, Any] = {"funnel": funnel(counts), "submissions": by_type.get("submitted", 0)}
    for name, (kind, key) in _BREAKDOWNS.items():
        rows = (await session.execute(_BY_KEY_SQL, {**params, "type": kind, "key": key})).all()
        out[name] = breakdown([(value, n) for value, n in rows])

    shown = by_type.get("summary_shown", 0)
    rejected = by_type.get("summary_rejected", 0)
    unavailable = by_type.get("summary_unavailable", 0)
    total = shown + rejected + unavailable
    out["summaries"] = {
        "total": total,
        "shown": shown,
        "rejected": rejected,
        "unavailable": unavailable,
        "shown_pct": pct(shown, total),
        "rejected_pct": pct(rejected, total),
        "unavailable_pct": pct(unavailable, total),
    }
    return out

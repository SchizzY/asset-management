import hmac
import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.services import events
from app.services import market_data
from app.services import recommendation
from app.services import scoring
from app.services import stats
from app.services import summary
from app.services import vault
from app.core.auth import current_admin, current_user
from app.db.session import deadline, get_session, get_unscoped_session
from app.db.models import Assessment, AssessmentSummary, UserKey
from app.schemas import (
    INPUT_VERSION,
    AssessmentCreated,
    AssessmentListItem,
    AssessmentRequest,
    AssessmentResult,
    EventIn,
    Holding,
    MarketDataOut,
    Portfolio,
    StatsOut,
    SummaryOut,
)

log = logging.getLogger("asset-management.assessments")

router = APIRouter()


@router.get("/")
def hello() -> dict[str, str]:
    return {"message": "Hello, world"}


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_assessment(
    payload: AssessmentRequest,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    user_id: str = Depends(current_user),  # the same value get_session used, not re-checked
    x_visit_id: str | None = Header(None),
) -> AssessmentCreated:
    # Our clock, never the client's: age is taken on this date, and created_at
    # is the same instant so the row shows which day it was scored on.
    submitted_at = datetime.now(UTC)
    result = scoring.score(scoring.Answers.from_request(payload), submitted_at.date())
    record = result.to_record()
    portfolio = recommendation.recommend(
        result.profile,
        payload.exclusions,
        payload.base_currency,
        payload.initial_amount,
        payload.monthly_contribution,
        scoring_version=result.version,
        limits=[lim.code for lim in result.limits],
    )
    # One INSERT with answers, score and portfolio together; the row is never updated.
    # The personal parts are locked with the user's own key (vault.py), so erasing
    # the key later makes them unreadable without touching the row.
    row_id = uuid.uuid4()
    async with deadline():
        try:
            key = await vault.data_key(session, user_id, create=True)
        except vault.Erased:
            raise HTTPException(status.HTTP_410_GONE, "This account has been deleted.") from None
        row = Assessment(
            id=row_id,
            created_at=submitted_at,
            input_version=INPUT_VERSION,
            profile=result.profile,
            scoring_version=result.version,
            recommendation_version=portfolio.version,
            user_id=user_id,
            **vault.lock_columns(
                row_id, user_id, key, payload.model_dump(mode="json", by_alias=True),
                record, portfolio.to_record(),
            ),
        )
        session.add(row)
        await session.commit()
    log.info(
        "stored assessment id=%s input_version=%d scoring=%s recommendation=%s currency=%s",
        row.id, row.input_version, result.version, portfolio.version, payload.base_currency,
    )
    # After the response is sent, in its own short insert: never slows or fails the submit.
    background.add_task(
        events.record, "submitted", visit_id=events.parse_visit_id(x_visit_id),
        profile=result.profile, binding_limit=(record["binding_limit"] or {}).get("code"),
    )
    return AssessmentCreated(
        id=row.id,
        profile=result.profile,
        scoring_version=result.version,
        binding_limit=record["binding_limit"],
        reasons=scoring.explain(record),
    )


# The account page lists this many; more than anyone takes in a sitting.
LIST_LIMIT = 50


@router.get("/assessments")
async def list_assessments(session: AsyncSession = Depends(get_session)) -> list[AssessmentListItem]:
    """The signed-in user's results, newest first, at most LIST_LIMIT.

    Row-level security already limits the rows to the caller. Only the readable
    columns are selected: the locked personal part is never read or opened here.
    Left out, like GET /assessments/{id} answers 404 for them: rows with no stored
    result, and locked rows whose key was erased (an erased user gets an empty list).
    """
    own_key = exists().where(UserKey.user_id == Assessment.user_id)
    query = (
        select(
            Assessment.id, Assessment.created_at, Assessment.profile,
            Assessment.scoring_version, Assessment.recommendation_version,
        )
        .where(
            Assessment.scoring.is_not(None),
            Assessment.recommendation.is_not(None),
            or_(Assessment.personal.is_(None), own_key),
        )
        .order_by(Assessment.created_at.desc(), Assessment.id.desc())
        .limit(LIST_LIMIT)
    )
    async with deadline():
        rows = (await session.execute(query)).mappings().all()
    return [AssessmentListItem.model_validate(dict(row)) for row in rows]


NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")


def _portfolio(rec: dict) -> Portfolio:
    return Portfolio(
        version=rec["version"],
        base_currency=rec["inputs"]["base_currency"],
        exclusions=rec["inputs"]["exclusions"],
        targets_variant=rec["targets_variant"],
        crypto_moved_by=rec["crypto_moved_by"],
        fx_note=rec["fx_note"],
        universe_as_of=rec["universe"]["as_of"],
        lines=[
            Holding(
                sleeve=ln["sleeve"],
                weight=ln["weight"],
                ticker=ln["ticker"],
                name=(ln["instrument"] or {}).get("name"),
                expense_ratio_pct=(ln["instrument"] or {}).get("expense_ratio_pct"),
                filled_from=ln["filled_from"],
                notes=ln["notes"],
                initial_amount=ln["initial_amount"],
                monthly_amount=ln["monthly_amount"],
            )
            for ln in rec["lines"]
        ],
    )


async def _load(assessment_id: str, session: AsyncSession) -> AssessmentResult:
    """The stored result plus fund figures fetched now; 404 if there's nothing to show."""
    try:
        key = uuid.UUID(assessment_id)
    except ValueError:
        raise NOT_FOUND from None
    async with deadline():
        row = await session.get(Assessment, key)
    # Rows stored before scoring or recommendations existed have no result to show.
    if row is None or row.scoring is None or row.recommendation is None:
        raise NOT_FOUND
    scoring.get_version(row.scoring_version)  # refuses a record no known scorer wrote
    rec = row.recommendation
    if row.personal is not None:
        async with deadline():
            key = await vault.data_key(session, row.user_id, create=False)
        if key is None:  # erased: the answers can't be read by anyone any more
            raise NOT_FOUND
        rec = vault.open_row(row, key)["recommendation"]
    # Prices aren't stored: fetched now, live where possible, snapshot.json otherwise.
    # Never raises; bounded by market_data.MARKET_DATA_TIMEOUT.
    tickers = [ln["ticker"] for ln in rec["lines"] if ln["ticker"]]
    prices = await market_data.get_metrics(tickers)
    return AssessmentResult(
        id=row.id,
        created_at=row.created_at,
        profile=row.profile,
        scoring_version=row.scoring_version,
        binding_limit=row.scoring["binding_limit"],
        reasons=scoring.explain(row.scoring),
        portfolio=_portfolio(rec),
        market_data=MarketDataOut.model_validate(prices.to_record()),
    )


@router.get("/assessments/{assessment_id}")
async def get_assessment(
    assessment_id: str, background: BackgroundTasks, session: AsyncSession = Depends(get_session)
) -> AssessmentResult:
    result = await _load(assessment_id, session)
    background.add_task(
        events.record, "market_data", source=result.market_data.source
    )
    return result


def _summary_out(row: AssessmentSummary) -> SummaryOut:
    return SummaryOut(
        text=row.text, model=row.model, prompt_version=row.prompt_version, created_at=row.created_at
    )


@router.get("/assessments/{assessment_id}/summary")
async def get_summary(
    assessment_id: str, background: BackgroundTasks, session: AsyncSession = Depends(get_session)
) -> SummaryOut:
    """The "In plain words" AI summary: the stored one, or written now and stored.

    text is null when there is none to show (model unavailable, or its answer
    failed summary.check); nothing is stored then, so a later visit can try again.
    """
    result = await _load(assessment_id, session)

    def note(kind: str, **data: str) -> None:
        background.add_task(events.record, kind, **data)

    async with deadline():
        stored = await session.get(AssessmentSummary, result.id)
    if stored is not None:
        note("summary_shown")
        return _summary_out(stored)

    given = summary.facts(result)
    text = await summary.generate(given)  # bounded by summary.TIMEOUT_S, never raises
    if text is None:
        note("summary_unavailable")
        return SummaryOut()
    problem = summary.check(text, given)
    if problem:
        log.warning("summary rejected for id=%s: %s", result.id, problem)
        note("summary_rejected", reason=summary.reject_category(problem))
        return SummaryOut()

    row = AssessmentSummary(
        assessment_id=result.id,
        created_at=datetime.now(UTC),
        prompt_version=summary.PROMPT_VERSION,
        model=summary.MODEL,
        facts=given,
        text=text,
    )
    session.add(row)
    try:
        async with deadline():
            await session.commit()
    except IntegrityError:
        # Opened twice at once and the other request stored first: show that one.
        await session.rollback()
        async with deadline():
            stored = await session.get(AssessmentSummary, result.id)
        if stored is None:
            return SummaryOut()
        note("summary_shown")
        return _summary_out(stored)
    log.info("stored summary id=%s model=%s prompt=%s", result.id, row.model, row.prompt_version)
    note("summary_shown")
    return _summary_out(row)


@router.delete("/me/data-key", status_code=status.HTTP_204_NO_CONTENT)
async def erase_data_key(
    session: AsyncSession = Depends(get_session), user_id: str = Depends(current_user)
) -> Response:
    """Erase the signed-in user (crypto-shredding): delete their data key, so every
    personal part of their assessments is unreadable for good. The rows themselves
    are never changed. Called by the web server just before it deletes the login.
    Idempotent: 204 whether or not there was a key."""
    async with deadline():
        await vault.erase(session, user_id)
        await session.commit()
    log.info("data key erased")  # no ids: nothing in the logs ties a person to their rows
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/events", status_code=status.HTTP_204_NO_CONTENT)
async def post_event(event: EventIn) -> Response:
    """A questionnaire step reported by the browser. Always 204 once valid: a write
    that fails is logged and dropped, never reported back."""
    data = {"part": event.part} if event.part else {}
    await events.record(event.type, visit_id=event.visit_id, **data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- stats ----------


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


@router.get("/stats", dependencies=[Depends(require_stats_access)])
async def get_stats(
    days: int | None = Query(None, ge=1, le=3650),
    session: AsyncSession = Depends(get_unscoped_session),
) -> StatsOut:
    """Counts over the last `days` days, or all time when it's left out."""
    now = datetime.now(UTC)
    async with deadline():
        counts = await stats.compute(session, now - timedelta(days=days) if days else None)
    return StatsOut.model_validate({**counts, "days": days, "generated_at": now})

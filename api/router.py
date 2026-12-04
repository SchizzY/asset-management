import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

import market_data
import recommendation
import scoring
from db import deadline, get_session
from models import Assessment
from schemas import (
    INPUT_VERSION,
    AssessmentCreated,
    AssessmentRequest,
    AssessmentResult,
    Holding,
    MarketDataOut,
    Portfolio,
)

log = logging.getLogger("asset-management.assessments")

router = APIRouter()


@router.get("/")
def hello() -> dict[str, str]:
    return {"message": "Hello, world"}


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_assessment(
    payload: AssessmentRequest, session: AsyncSession = Depends(get_session)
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
    row = Assessment(
        created_at=submitted_at,
        input_version=INPUT_VERSION,
        inputs=payload.model_dump(mode="json", by_alias=True),
        profile=result.profile,
        scoring_version=result.version,
        scoring=record,
        recommendation_version=portfolio.version,
        recommendation=portfolio.to_record(),
    )
    session.add(row)
    async with deadline():
        await session.commit()
    log.info(
        "stored assessment id=%s input_version=%d scoring=%s recommendation=%s currency=%s",
        row.id, row.input_version, result.version, portfolio.version, payload.base_currency,
    )
    return AssessmentCreated(
        id=row.id,
        profile=result.profile,
        scoring_version=result.version,
        binding_limit=record["binding_limit"],
        reasons=scoring.explain(record),
    )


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


@router.get("/assessments/{assessment_id}")
async def get_assessment(
    assessment_id: str, session: AsyncSession = Depends(get_session)
) -> AssessmentResult:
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

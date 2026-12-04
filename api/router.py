import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from db import deadline, get_session
import scoring
from models import Assessment
from schemas import INPUT_VERSION, AssessmentCreated, AssessmentRequest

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
    # One INSERT with answers and score together; the row is never updated.
    row = Assessment(
        created_at=submitted_at,
        input_version=INPUT_VERSION,
        inputs=payload.model_dump(mode="json", by_alias=True),
        profile=result.profile,
        scoring_version=result.version,
        scoring=record,
    )
    session.add(row)
    async with deadline():
        await session.commit()
    log.info(
        "stored assessment id=%s input_version=%d scoring=%s currency=%s",
        row.id, row.input_version, result.version, payload.base_currency,
    )
    return AssessmentCreated(
        id=row.id,
        profile=result.profile,
        scoring_version=result.version,
        binding_limit=record["binding_limit"],
        reasons=scoring.explain(record),
    )

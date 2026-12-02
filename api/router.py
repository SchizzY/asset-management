import logging

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from db import deadline, get_session
from models import Assessment
from schemas import INPUT_VERSION, AssessmentRequest

log = logging.getLogger("asset-management.assessments")

router = APIRouter()


@router.get("/")
def hello() -> dict[str, str]:
    return {"message": "Hello, world"}


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_assessment(
    payload: AssessmentRequest, session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    record = Assessment(
        input_version=INPUT_VERSION,
        inputs=payload.model_dump(mode="json", by_alias=True),
    )
    session.add(record)
    async with deadline():
        await session.commit()
    log.info(
        "stored assessment id=%s input_version=%d currency=%s",
        record.id, record.input_version, payload.base_currency,
    )
    return {"id": str(record.id), "message": "assessments"}

"""/assessments and /me/data-key. HTTP only: the work is in controllers/assessments.py."""

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers import assessments as controller
from app.core.auth import current_user
from app.db.session import get_session
from app.schemas import (
    AssessmentCreated,
    AssessmentListItem,
    AssessmentRequest,
    AssessmentResult,
    SummaryOut,
)

router = APIRouter()


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_assessment(
    payload: AssessmentRequest,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    user_id: str = Depends(current_user),  # the same value get_session used, not re-checked
    x_visit_id: str | None = Header(None),
) -> AssessmentCreated:
    return await controller.create(payload, background, session, user_id, x_visit_id)


@router.get("/assessments")
async def list_assessments(session: AsyncSession = Depends(get_session)) -> list[AssessmentListItem]:
    """The signed-in user's results, newest first, at most LIST_LIMIT.

    Row-level security already limits the rows to the caller. Only the readable
    columns are selected: the locked personal part is never read or opened here.
    Left out, like GET /assessments/{id} answers 404 for them: rows with no stored
    result, and locked rows whose key was erased (an erased user gets an empty list).
    """
    return await controller.list_for_user(session)


@router.get("/assessments/{assessment_id}")
async def get_assessment(
    assessment_id: str, background: BackgroundTasks, session: AsyncSession = Depends(get_session)
) -> AssessmentResult:
    return await controller.get(assessment_id, background, session)


@router.get("/assessments/{assessment_id}/summary")
async def get_summary(
    assessment_id: str, background: BackgroundTasks, session: AsyncSession = Depends(get_session)
) -> SummaryOut:
    """The "In plain words" AI summary: the stored one, or written now and stored.

    text is null when there is none to show (model unavailable, or its answer
    failed summary.check); nothing is stored then, so a later visit can try again.
    """
    return await controller.get_summary(assessment_id, background, session)


@router.delete("/me/data-key", status_code=status.HTTP_204_NO_CONTENT)
async def erase_data_key(
    session: AsyncSession = Depends(get_session), user_id: str = Depends(current_user)
) -> Response:
    """Erase the signed-in user (crypto-shredding): delete their data key, so every
    personal part of their assessments is unreadable for good. The rows themselves
    are never changed. Called by the web server just before it deletes the login.
    Idempotent: 204 whether or not there was a key."""
    return await controller.erase_data_key(session, user_id)

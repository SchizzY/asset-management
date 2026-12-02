"""Database tables.

Assessments are immutable: the app only ever INSERTs, and the database
enforces it with a trigger that rejects UPDATE and DELETE (see the first
Alembic migration), so a bug or a stray script can't rewrite history.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Version of the questionnaire payload shape, so old records stay readable.
    input_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The validated answers exactly as accepted (camelCase keys, as submitted).
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

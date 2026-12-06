"""Database tables.

Assessments are immutable: the app only ever INSERTs, and the database
enforces it with a trigger that rejects UPDATE and DELETE (see the first
Alembic migration), so a bug or a stray script can't rewrite history.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Assessment(Base):
    __tablename__ = "assessments"
    __table_args__ = (Index("ix_assessments_user_id", "user_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    # Version of the questionnaire payload shape, so old records stay readable.
    input_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The validated answers exactly as accepted (camelCase keys, as submitted).
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Written in the same INSERT as the answers (see migration 0002). Null only on
    # rows stored before scoring existed, which can never be backfilled.
    profile: Mapped[str | None] = mapped_column(Text)
    scoring_version: Mapped[str | None] = mapped_column(Text)
    # scoring.Result.to_record(): every number and limit behind the profile.
    scoring: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Same INSERT again (migration 0003). recommendation.Recommendation.to_record(),
    # without market data: prices are fetched when the result is read.
    recommendation_version: Mapped[str | None] = mapped_column(Text)
    recommendation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Better Auth's user id (migration 0006), part of the immutable record. Row-level
    # security shows the API only the signed-in user's rows. Null only on rows from
    # before accounts, which no one can open in the app.
    user_id: Mapped[str | None] = mapped_column(Text)
    # Crypto-shredding (migration 0007): the personal part of inputs, scoring and
    # recommendation (personal.py), locked with the user's data key (crypto.py).
    # inputs is {} on these rows; the readable records stay in scoring/recommendation.
    personal: Mapped[bytes | None] = mapped_column(BYTEA)
    personal_key_version: Mapped[int | None] = mapped_column(Integer)
    sealed_sha256: Mapped[bytes | None] = mapped_column(BYTEA)


class UserKey(Base):
    """A customer's data key, wrapped with the master key (migration 0007). Deleting the
    row erases the customer: their personal parts can never be opened again."""

    __tablename__ = "user_keys"

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    wrapped_key: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AssessmentSummary(Base):
    """The "In plain words" AI summary: written once, the first time a result is
    opened, then never changed (migration 0004). See summary.py."""

    __tablename__ = "assessment_summaries"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    # Exactly what the model was given: the summary can only use these facts.
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)


class Event(Base):
    """One thing that happened, for the /stats page (migration 0005). Codes only,
    never answers or anything personal; insert-only like assessments. The type
    allow-list and size limit are CHECKs in the migration. See events.py."""

    __tablename__ = "events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    # No foreign key: a lost or early event must never block the record it describes.
    assessment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Random id kept with the browser's questionnaire draft; counts the funnel per visit.
    visit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class ErasedUser(Base):
    """A customer who was erased (migration 0008): never give them a new data key."""

    __tablename__ = "erased_users"

    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    erased_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

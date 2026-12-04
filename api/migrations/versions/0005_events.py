"""Add the insert-only events table behind the /stats page.

One row per thing that happened (a step completed, a submission, a summary shown,
...), holding only codes: never answers, notes or anything about a person. No
foreign key to assessments, so an event can never block or be blocked by the
record it describes. Like assessments, the table rejects UPDATE, DELETE and
TRUNCATE. The type list here must match events.TYPES.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = (
    "questionnaire_started",
    "step_completed",
    "review_opened",
    "submitted",
    "submit_failed",
    "summary_shown",
    "summary_rejected",
    "summary_unavailable",
    "market_data",
)


def upgrade() -> None:
    allowed = ", ".join(f"'{t}'" for t in TYPES)
    op.create_table(
        "events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("assessment_id", postgresql.UUID(as_uuid=True)),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.CheckConstraint(f"type IN ({allowed})", name="events_type_allowed"),
        # Codes only: a small flat object, so nothing like an answer set fits.
        sa.CheckConstraint(
            "jsonb_typeof(data) = 'object' AND length(data::text) <= 256", name="events_data_small"
        ),
    )
    op.create_index("ix_events_created_at", "events", ["created_at"])
    op.execute(
        """
        CREATE FUNCTION events_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'events are immutable: % is not allowed', TG_OP
                USING ERRCODE = 'restrict_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER events_no_update_delete
        BEFORE UPDATE OR DELETE ON events
        FOR EACH ROW EXECUTE FUNCTION events_immutable();
        """
    )
    op.execute(
        """
        CREATE TRIGGER events_no_truncate
        BEFORE TRUNCATE ON events
        FOR EACH STATEMENT EXECUTE FUNCTION events_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS events_no_truncate ON events")
    op.execute("DROP TRIGGER IF EXISTS events_no_update_delete ON events")
    op.drop_table("events")
    op.execute("DROP FUNCTION IF EXISTS events_immutable()")

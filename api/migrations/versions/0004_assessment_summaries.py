"""Store the "In plain words" AI summary, once per assessment, never changed.

One row per assessment (the primary key is the assessment id), written the first
time the result is opened. It records the model, the prompt version and the exact
facts the model was given, so the summary can be explained later. Like
assessments, the table rejects UPDATE, DELETE and TRUNCATE.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assessment_summaries",
        sa.Column(
            "assessment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assessments.id"),
            primary_key=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("facts", postgresql.JSONB(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
    )
    op.execute(
        """
        CREATE FUNCTION assessment_summaries_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'assessment summaries are immutable: % is not allowed', TG_OP
                USING ERRCODE = 'restrict_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER assessment_summaries_no_update_delete
        BEFORE UPDATE OR DELETE ON assessment_summaries
        FOR EACH ROW EXECUTE FUNCTION assessment_summaries_immutable();
        """
    )
    op.execute(
        """
        CREATE TRIGGER assessment_summaries_no_truncate
        BEFORE TRUNCATE ON assessment_summaries
        FOR EACH STATEMENT EXECUTE FUNCTION assessment_summaries_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS assessment_summaries_no_truncate ON assessment_summaries")
    op.execute("DROP TRIGGER IF EXISTS assessment_summaries_no_update_delete ON assessment_summaries")
    op.drop_table("assessment_summaries")
    op.execute("DROP FUNCTION IF EXISTS assessment_summaries_immutable()")

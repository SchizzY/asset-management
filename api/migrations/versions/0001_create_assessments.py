"""Create the insert-only assessments table.

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("input_version", sa.Integer(), nullable=False),
        sa.Column("inputs", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_assessments_created_at", "assessments", ["created_at"])

    # Immutability enforced by the database, not just the app.
    op.execute(
        """
        CREATE FUNCTION assessments_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'assessments are immutable: % is not allowed', TG_OP
                USING ERRCODE = 'restrict_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER assessments_no_update_delete
        BEFORE UPDATE OR DELETE ON assessments
        FOR EACH ROW EXECUTE FUNCTION assessments_immutable();
        """
    )
    op.execute(
        """
        CREATE TRIGGER assessments_no_truncate
        BEFORE TRUNCATE ON assessments
        FOR EACH STATEMENT EXECUTE FUNCTION assessments_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS assessments_no_truncate ON assessments")
    op.execute("DROP TRIGGER IF EXISTS assessments_no_update_delete ON assessments")
    op.drop_table("assessments")
    op.execute("DROP FUNCTION IF EXISTS assessments_immutable()")

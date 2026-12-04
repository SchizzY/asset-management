"""Store the scoring result in the same INSERT as the answers.

Adds profile, scoring_version and the full Result.to_record() (JSONB). The
columns are nullable only because rows written before this migration can never
be backfilled (the table is immutable). A NOT VALID check makes every new row
carry all three, with profile and version matching the stored record, so the
row can't disagree with its own explanation. The 0001 triggers are untouched.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROFILES = ("conservative", "moderately_conservative", "balanced", "growth", "aggressive")


def upgrade() -> None:
    op.add_column("assessments", sa.Column("profile", sa.Text(), nullable=True))
    op.add_column("assessments", sa.Column("scoring_version", sa.Text(), nullable=True))
    op.add_column("assessments", sa.Column("scoring", postgresql.JSONB(), nullable=True))
    profiles = ", ".join(f"'{p}'" for p in PROFILES)
    # NOT VALID: enforced for every new INSERT, existing pre-scoring rows are left alone.
    op.execute(
        f"""
        ALTER TABLE assessments ADD CONSTRAINT assessments_scored CHECK (COALESCE(
            profile IN ({profiles})
            AND scoring->>'profile' = profile
            AND scoring->>'version' = scoring_version,
            false  -- a CHECK passes on NULL, so any missing piece must fail explicitly
        )) NOT VALID
        """
    )


def downgrade() -> None:
    op.drop_constraint("assessments_scored", "assessments")
    op.drop_column("assessments", "scoring")
    op.drop_column("assessments", "scoring_version")
    op.drop_column("assessments", "profile")

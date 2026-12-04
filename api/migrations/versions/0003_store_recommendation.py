"""Store the recommended portfolio in the same INSERT as the answers and score.

Adds recommendation_version and the full Recommendation.to_record() (JSONB). Market
data is not stored: prices are fetched when the result is read (GET), live where
possible and from snapshot.json otherwise.

As in 0002, the columns are nullable only for rows written before this migration,
and a NOT VALID check makes every new row carry a recommendation whose version and
profile agree with the row.
Postgres tests CHECK constraints in name order, so this one is named to run after
assessments_scored: a row with no score at all is reported as unscored.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assessments", sa.Column("recommendation_version", sa.Text(), nullable=True))
    op.add_column("assessments", sa.Column("recommendation", postgresql.JSONB(), nullable=True))
    op.execute(
        """
        ALTER TABLE assessments ADD CONSTRAINT assessments_with_recommendation CHECK (COALESCE(
            recommendation->>'version' = recommendation_version
            AND recommendation->>'profile' = profile,
            false  -- a CHECK passes on NULL, so any missing piece must fail explicitly
        )) NOT VALID
        """
    )


def downgrade() -> None:
    op.drop_constraint("assessments_with_recommendation", "assessments")
    op.drop_column("assessments", "recommendation")
    op.drop_column("assessments", "recommendation_version")

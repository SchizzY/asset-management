"""Remember who was erased, so an erased customer never gets a new data key.

Account deletion erases the data key (DELETE /me/data-key), then Better Auth deletes
the login. A submit already in flight, or from another tab, still holds a valid
token for a few minutes and would otherwise make a fresh key that nothing ever
erases. erased_users is that lasting marker: vault.data_key refuses to create a key
for anyone in it. It holds only the random user id, which the rows already carry.

Row-level security as for user_keys: the API sees and inserts only its own row.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CURRENT_USER = "current_setting('app.user_id', true)"


def upgrade() -> None:
    op.create_table(
        "erased_users",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column(
            "erased_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.execute("ALTER TABLE erased_users ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY own_marker ON erased_users TO PUBLIC "
        f"USING (user_id = {CURRENT_USER}) WITH CHECK (user_id = {CURRENT_USER})"
    )
    # Default privileges (create_app_role.sql) give asset_management_app SELECT and INSERT here,
    # but only for tables made after the role; grant explicitly too.
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'asset_management_app') THEN
                GRANT SELECT, INSERT ON erased_users TO asset_management_app;
            END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("erased_users")

"""Lock each customer's personal answers with their own key (crypto-shredding).

- assessments.personal: the locked personal part (personal.py says which fields),
  AES-256-GCM with the customer's data key, bound to the row (crypto.py).
- assessments.personal_key_version: the format of that locked part (1 =
  personal/v1). Which master key wraps the customer's data key is on user_keys
  (key_version), which a master-key rotation updates; this row never changes.
- assessments.sealed_sha256: SHA-256 over the row as written (personal.sealed_sha256),
  so anyone can show later that nothing changed, even after erasure.
- assessments_personal_locked (NOT VALID, so new rows only): a new row must carry
  all three, and no answers in plain text (inputs = {}).
- user_keys: one wrapped data key per customer. Row-level security limits the API
  to the signed-in user's own row, for SELECT, INSERT and DELETE. Deleting it is how
  a customer is erased: their rows stay, unchanged, but can't be read by anyone.
  The one DELETE right the API has anywhere. No immutability trigger: a master-key
  rotation (scripts/rotate_master_key.py, as the owner) re-wraps these keys.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CURRENT_USER = "current_setting('app.user_id', true)"


def upgrade() -> None:
    op.add_column("assessments", sa.Column("personal", postgresql.BYTEA(), nullable=True))
    op.add_column("assessments", sa.Column("personal_key_version", sa.Integer(), nullable=True))
    op.add_column("assessments", sa.Column("sealed_sha256", postgresql.BYTEA(), nullable=True))
    op.execute(
        """
        ALTER TABLE assessments ADD CONSTRAINT assessments_personal_locked CHECK (COALESCE(
            personal IS NOT NULL
            AND personal_key_version IS NOT NULL
            AND octet_length(sealed_sha256) = 32
            AND inputs = '{}'::jsonb,
            false  -- a CHECK passes on NULL, so any missing piece must fail explicitly
        )) NOT VALID
        """
    )

    op.create_table(
        "user_keys",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column("wrapped_key", postgresql.BYTEA(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.execute("ALTER TABLE user_keys ENABLE ROW LEVEL SECURITY")
    # TO PUBLIC, as in 0006: every login but the owner.
    op.execute(
        f"CREATE POLICY own_key ON user_keys TO PUBLIC "
        f"USING (user_id = {CURRENT_USER}) WITH CHECK (user_id = {CURRENT_USER})"
    )
    # Default privileges (create_app_role.sql) give SELECT and INSERT; erasure needs
    # DELETE too. If the role doesn't exist yet, create_app_role.sql grants it.
    op.execute(
        """
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'asset_management_app') THEN
                GRANT DELETE ON user_keys TO asset_management_app;
            END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.drop_table("user_keys")
    op.drop_constraint("assessments_personal_locked", "assessments")
    op.drop_column("assessments", "sealed_sha256")
    op.drop_column("assessments", "personal_key_version")
    op.drop_column("assessments", "personal")

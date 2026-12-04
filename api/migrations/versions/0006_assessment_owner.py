"""Each assessment belongs to a signed-in user; the database shows each user only their own.

- assessments.user_id: Better Auth's user id (text), written in the same single
  INSERT and part of the immutable record. Rows from before accounts keep NULL:
  they can't be backfilled, and with the policies below no one can open them in
  the app any more (the owner login can still read them for audit).
- assessments_owned: NOT VALID, like 0002 and 0003, so it binds every new row only.
- Row-level security for every login but the owner (in practice the API's, asset_management_app):
  - assessments: read and insert only rows whose user_id equals the transaction's
    app.user_id (set per transaction by db.get_session). Nothing set: 0 rows.
  - assessment_summaries: no user_id of its own; a summary is visible, and can be
    added, only when its assessment is visible. That also closes the gap the foreign
    key leaves (Postgres checks foreign keys with RLS bypassed).
  No UPDATE or DELETE policies: the API has no such grants, and the triggers refuse
  them anyway.
- The owner bypasses RLS (it owns the tables), which migrations need. The API
  refuses to start if it logs in as the owner (db.check_not_privileged).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Text compared as text: an unset setting reads as '' (or NULL), which matches nothing.
CURRENT_USER = "current_setting('app.user_id', true)"


def upgrade() -> None:
    op.add_column("assessments", sa.Column("user_id", sa.Text(), nullable=True))
    op.execute(
        "ALTER TABLE assessments ADD CONSTRAINT assessments_owned "
        "CHECK (user_id IS NOT NULL AND user_id <> '') NOT VALID"
    )
    op.create_index("ix_assessments_user_id", "assessments", ["user_id", "created_at"])

    op.execute("ALTER TABLE assessments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE assessment_summaries ENABLE ROW LEVEL SECURITY")
    # TO PUBLIC: every login except the owner, so the policies don't depend on
    # asset_management_app existing yet (on a fresh database it's created after this). Only
    # asset_management_app has table grants; any login given them later is scoped the same way.
    to = "PUBLIC"
    op.execute(
        f"CREATE POLICY own_rows_read ON assessments FOR SELECT TO {to} "
        f"USING (user_id = {CURRENT_USER})"
    )
    op.execute(
        f"CREATE POLICY own_rows_insert ON assessments FOR INSERT TO {to} "
        f"WITH CHECK (user_id = {CURRENT_USER})"
    )
    # The subquery runs under assessments' own policy, so it only finds the
    # caller's assessments.
    op.execute(
        f"CREATE POLICY own_summaries_read ON assessment_summaries FOR SELECT TO {to} "
        "USING (EXISTS (SELECT 1 FROM assessments a WHERE a.id = assessment_id))"
    )
    op.execute(
        f"CREATE POLICY own_summaries_insert ON assessment_summaries FOR INSERT TO {to} "
        "WITH CHECK (EXISTS (SELECT 1 FROM assessments a WHERE a.id = assessment_id))"
    )


def downgrade() -> None:
    for policy, table in [
        ("own_summaries_insert", "assessment_summaries"),
        ("own_summaries_read", "assessment_summaries"),
        ("own_rows_insert", "assessments"),
        ("own_rows_read", "assessments"),
    ]:
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
    op.execute("ALTER TABLE assessment_summaries DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE assessments DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_assessments_user_id", "assessments")
    op.drop_constraint("assessments_owned", "assessments")
    op.drop_column("assessments", "user_id")

"""Agent evaluation runs started from the Evaluation Lab (per student).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

# One row per run of the scripted agent suite. `results` holds one small JSON object per case
# (what was asked, which agents and tools ran, which rules failed, a masked copy of the answer),
# appended as each case finishes so the page can show progress. `summary` is filled in at the end.
UPGRADE = [
    """
    CREATE TABLE agent_eval_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      label text,
      config jsonb NOT NULL,
      status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
      total integer NOT NULL DEFAULT 0,
      done integer NOT NULL DEFAULT 0,
      results jsonb NOT NULL DEFAULT '[]'::jsonb,
      summary jsonb,
      error text,
      created_at timestamptz NOT NULL DEFAULT now(),
      started_at timestamptz,
      finished_at timestamptz
    )
    """,
    "CREATE INDEX agent_eval_runs_user_idx ON agent_eval_runs (user_id, created_at DESC)",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON agent_eval_runs TO mindnest_app",
    "ALTER TABLE agent_eval_runs ENABLE ROW LEVEL SECURITY",
    """
    CREATE POLICY agent_eval_runs_owner ON agent_eval_runs FOR ALL TO mindnest_app
      USING (user_id = app_current_user_id())
      WITH CHECK (user_id = app_current_user_id())
    """,
]

DOWNGRADE = ["DROP TABLE IF EXISTS agent_eval_runs"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(sa.text(statement))

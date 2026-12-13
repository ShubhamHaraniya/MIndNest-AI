"""RAG ablation runs started from the Evaluation Lab (per student).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

# One row per run of the retrieval ablation. `summary` is the small headline shown in the list;
# `result` is everything the page and the report need (80 configurations, the per-question matrix,
# the analysis and examples of what was retrieved), filled in when the run finishes.
UPGRADE = [
    """
    CREATE TABLE rag_ablation_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      label text,
      config jsonb NOT NULL,
      status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
      phase text,
      total integer NOT NULL DEFAULT 0,
      done integer NOT NULL DEFAULT 0,
      summary jsonb,
      result jsonb,
      error text,
      created_at timestamptz NOT NULL DEFAULT now(),
      started_at timestamptz,
      finished_at timestamptz
    )
    """,
    "CREATE INDEX rag_ablation_runs_user_idx ON rag_ablation_runs (user_id, created_at DESC)",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON rag_ablation_runs TO mindnest_app",
    "ALTER TABLE rag_ablation_runs ENABLE ROW LEVEL SECURITY",
    """
    CREATE POLICY rag_ablation_runs_owner ON rag_ablation_runs FOR ALL TO mindnest_app
      USING (user_id = app_current_user_id())
      WITH CHECK (user_id = app_current_user_id())
    """,
]

DOWNGRADE = ["DROP TABLE IF EXISTS rag_ablation_runs"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(sa.text(statement))

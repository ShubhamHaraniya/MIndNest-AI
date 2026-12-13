"""Remove the old retrieval Evaluation Lab (datasets, runs and per-question results).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-04

The old lab scored a student's own subject against an imported question file. It is replaced by the
RAG ablation lab (0027), which brings its own corpus and questions, so these four tables are no longer
used. Their rows are dropped with them. Downgrading recreates the empty tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

DROP = [
    "DROP TABLE IF EXISTS eval_results",
    "DROP TABLE IF EXISTS eval_runs",
    "DROP TABLE IF EXISTS eval_cases",
    "DROP TABLE IF EXISTS eval_datasets",
]

RECREATE = [
    """
    CREATE TABLE eval_datasets (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      subject_id uuid REFERENCES subjects (id) ON DELETE SET NULL,
      name text NOT NULL,
      description text,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (user_id, name)
    )
    """,
    """
    CREATE TABLE eval_cases (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      dataset_id uuid NOT NULL REFERENCES eval_datasets (id) ON DELETE CASCADE,
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      case_key text NOT NULL,
      language text NOT NULL CHECK (language IN ('en', 'hi', 'gu')),
      question text NOT NULL,
      reference_answer text,
      answerable boolean NOT NULL DEFAULT true,
      evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
      tags text[] NOT NULL DEFAULT '{}',
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (dataset_id, case_key)
    )
    """,
    "CREATE INDEX eval_cases_dataset_idx ON eval_cases (dataset_id)",
    """
    CREATE TABLE eval_runs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      dataset_id uuid NOT NULL REFERENCES eval_datasets (id) ON DELETE CASCADE,
      label text,
      config jsonb NOT NULL,
      status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
      total integer NOT NULL DEFAULT 0,
      done integer NOT NULL DEFAULT 0,
      summary jsonb,
      error text,
      created_at timestamptz NOT NULL DEFAULT now(),
      started_at timestamptz,
      finished_at timestamptz
    )
    """,
    "CREATE INDEX eval_runs_user_idx ON eval_runs (user_id, created_at DESC)",
    """
    CREATE TABLE eval_results (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      run_id uuid NOT NULL REFERENCES eval_runs (id) ON DELETE CASCADE,
      case_id uuid NOT NULL REFERENCES eval_cases (id) ON DELETE CASCADE,
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      retrieved jsonb NOT NULL DEFAULT '[]'::jsonb,
      answer text,
      scores jsonb NOT NULL DEFAULT '{}'::jsonb,
      timings jsonb NOT NULL DEFAULT '{}'::jsonb,
      error text,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (run_id, case_id)
    )
    """,
    "GRANT SELECT, INSERT, UPDATE, DELETE ON eval_datasets, eval_cases, eval_runs, eval_results TO mindnest_app",
]

for _table in ("eval_datasets", "eval_cases", "eval_runs", "eval_results"):
    RECREATE.append(f"ALTER TABLE {_table} ENABLE ROW LEVEL SECURITY")
    RECREATE.append(
        f"""
        CREATE POLICY {_table}_owner ON {_table} FOR ALL TO mindnest_app
          USING (user_id = app_current_user_id())
          WITH CHECK (user_id = app_current_user_id())
        """
    )



def upgrade() -> None:
    for statement in DROP:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in RECREATE:
        op.execute(sa.text(statement))

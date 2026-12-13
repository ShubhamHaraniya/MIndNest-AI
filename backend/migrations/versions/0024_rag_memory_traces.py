"""Conversation memory, detailed execution traces and run metrics.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

# users.detailed_traces: the student's own switch. Off means a run keeps only its totals
# (agent_runs) and its audit steps (agent_steps); on means every stage of the run is also stored
# as a span in trace_spans and shown in the chat.
#
# conversations.memory_summary: the rolling summary of everything older than the last K turns.
# memory_summarized_until is the created_at of the newest message already folded into it.
#
# agent_runs.metrics: one small JSON object per run (retrieval attempts, confidence, conflicts,
# fallbacks, error counts) so runs can be compared without reading their spans.
#
# trace_spans: one row per stage of a run (router, retrieval, rerank, context, model call, tool
# call, guardrail). parent_id nests them. Text in `attrs` is masked and cut before it is stored.
UPGRADE: list[str] = [
    "ALTER TABLE users ADD COLUMN detailed_traces boolean NOT NULL DEFAULT false",
    "ALTER TABLE conversations ADD COLUMN memory_summary text NOT NULL DEFAULT ''",
    "ALTER TABLE conversations ADD COLUMN memory_summarized_until timestamptz",
    "ALTER TABLE agent_runs ADD COLUMN metrics jsonb",
    """
    CREATE TABLE trace_spans (
      id uuid PRIMARY KEY,
      run_id uuid NOT NULL REFERENCES agent_runs (id) ON DELETE CASCADE,
      user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
      parent_id uuid,
      seq integer NOT NULL,
      kind text NOT NULL CHECK (kind IN
        ('run', 'memory', 'router', 'agent', 'retrieval', 'rerank', 'context', 'llm', 'tool', 'guardrail')),
      name text NOT NULL,
      status text NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'error', 'skipped')),
      start_ms integer NOT NULL DEFAULT 0 CHECK (start_ms >= 0),
      duration_ms integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
      prompt_tokens integer NOT NULL DEFAULT 0,
      completion_tokens integer NOT NULL DEFAULT 0,
      error text,
      attrs jsonb NOT NULL DEFAULT '{}',
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX trace_spans_run_idx ON trace_spans (run_id, seq)",
    "CREATE INDEX trace_spans_user_created_idx ON trace_spans (user_id, created_at)",
    "GRANT SELECT, INSERT, DELETE ON trace_spans TO mindnest_app",
    "ALTER TABLE trace_spans ENABLE ROW LEVEL SECURITY",
    """
    CREATE POLICY trace_spans_owner ON trace_spans FOR ALL TO mindnest_app
      USING (user_id = app_current_user_id())
      WITH CHECK (user_id = app_current_user_id())
    """,
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS trace_spans",
    "ALTER TABLE agent_runs DROP COLUMN IF EXISTS metrics",
    "ALTER TABLE conversations DROP COLUMN IF EXISTS memory_summarized_until",
    "ALTER TABLE conversations DROP COLUMN IF EXISTS memory_summary",
    "ALTER TABLE users DROP COLUMN IF EXISTS detailed_traces",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(sa.text(statement))


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(sa.text(statement))

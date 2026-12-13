"""A student's default way of answering from their notes.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-14

`users.rag_mode` is the student's own default (dense, hybrid, hybrid_rerank or self_rag). NULL means
"use the server's default" (Self RAG). A chat message can still choose another type for itself.
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS rag_mode text "
        "CHECK (rag_mode IS NULL OR rag_mode IN ('dense', 'hybrid', 'hybrid_rerank', 'self_rag'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS rag_mode")

"""add semantic cache multi metadata

Revision ID: 20260521_0005
Revises: 20260520_0004
Create Date: 2026-05-21 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260521_0005"
down_revision = "20260520_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_turns", sa.Column("semantic_cache_mode", sa.Text(), nullable=True))
    op.add_column("conversation_turns", sa.Column("semantic_cache_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("conversation_turns", sa.Column("semantic_cache_combiner_model", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversation_turns", "semantic_cache_combiner_model")
    op.drop_column("conversation_turns", "semantic_cache_ids")
    op.drop_column("conversation_turns", "semantic_cache_mode")

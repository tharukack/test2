"""add openai token usage columns

Revision ID: 20260619_0009
Revises: 20260604_0008
Create Date: 2026-06-19 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260619_0009"
down_revision = "20260604_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversation_turns",
        sa.Column("openai_prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_total_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_cached_prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_uncached_prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_reasoning_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("openai_token_usage", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("conversation_turns", "openai_token_usage")
    op.drop_column("conversation_turns", "openai_reasoning_tokens")
    op.drop_column("conversation_turns", "openai_uncached_prompt_tokens")
    op.drop_column("conversation_turns", "openai_cached_prompt_tokens")
    op.drop_column("conversation_turns", "openai_total_tokens")
    op.drop_column("conversation_turns", "openai_completion_tokens")
    op.drop_column("conversation_turns", "openai_prompt_tokens")

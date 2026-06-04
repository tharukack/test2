"""add clean turn stats

Revision ID: 20260604_0008
Revises: 20260528_0007
Create Date: 2026-06-04 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260604_0008"
down_revision = "20260528_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversation_turns",
        sa.Column("clean_retry", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("clean_repaired", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )
    op.add_column(
        "conversation_turns",
        sa.Column("clean_reask", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )


def downgrade() -> None:
    op.drop_column("conversation_turns", "clean_reask")
    op.drop_column("conversation_turns", "clean_repaired")
    op.drop_column("conversation_turns", "clean_retry")

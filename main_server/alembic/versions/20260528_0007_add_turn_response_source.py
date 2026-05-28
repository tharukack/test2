"""add turn response source

Revision ID: 20260528_0007
Revises: 20260528_0006
Create Date: 2026-05-28 00:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260528_0007"
down_revision = "20260528_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_turns", sa.Column("response_source", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("conversation_turns", "response_source")

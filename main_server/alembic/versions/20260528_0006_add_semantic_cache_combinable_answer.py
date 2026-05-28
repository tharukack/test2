"""add semantic cache combinable answer

Revision ID: 20260528_0006
Revises: 20260521_0005
Create Date: 2026-05-28 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260528_0006"
down_revision = "20260521_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("semantic_response_cache", sa.Column("combinable_answer", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("semantic_response_cache", "combinable_answer")

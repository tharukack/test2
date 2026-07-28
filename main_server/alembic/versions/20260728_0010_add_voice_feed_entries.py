"""add voice feed entries

Revision ID: 20260728_0010
Revises: 20260619_0009
Create Date: 2026-07-28 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260728_0010"
down_revision = "20260619_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voice_feed_entries",
        sa.Column("entry_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("voice_feed_id", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("transcription", sa.Text(), nullable=False),
        sa.Column("client_timestamp_ms", sa.BigInteger(), nullable=True),
        sa.Column(
            "received_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "transcribed_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.UniqueConstraint(
            "voice_feed_id",
            "request_id",
            name="uq_voice_feed_entries_feed_request",
        ),
    )
    op.create_index(
        "idx_voice_feed_entries_feed_time",
        "voice_feed_entries",
        ["voice_feed_id", sa.text("received_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_voice_feed_entries_feed_time", table_name="voice_feed_entries")
    op.drop_table("voice_feed_entries")


"""baseline conversation schema

Revision ID: 20260318_0001
Revises:
Create Date: 2026-03-18 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260318_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_sessions",
        sa.Column("session_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("patient_id", sa.Text(), nullable=False),
        sa.Column("device_id", sa.Text(), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("ended_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column("app_version", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_index(
        "idx_conversation_sessions_patient_time",
        "conversation_sessions",
        ["patient_id", sa.text("started_at DESC")],
        unique=False,
    )

    op.create_table(
        "conversation_turns",
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("patient_id", sa.Text(), nullable=False),
        sa.Column("raw_query", sa.Text(), nullable=False),
        sa.Column("cleaned_queries", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("normalized_queries", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("classification", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_small_talk", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("needs_web_search", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("kb_item_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("calming_response", sa.Text(), nullable=True),
        sa.Column("small_talk_response", sa.Text(), nullable=True),
        sa.Column("final_response_text", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'started'")),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["conversation_sessions.session_id"], ondelete="CASCADE"),
    )
    op.create_index(
        "idx_conversation_turns_patient_time",
        "conversation_turns",
        ["patient_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "idx_conversation_turns_session_time",
        "conversation_turns",
        ["session_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "idx_conversation_turns_request",
        "conversation_turns",
        ["request_id"],
        unique=False,
    )

    op.create_table(
        "conversation_messages",
        sa.Column("message_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("patient_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("synced_with_hb", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["session_id"], ["conversation_sessions.session_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["turn_id"], ["conversation_turns.turn_id"], ondelete="SET NULL"),
    )
    op.create_index(
        "idx_conversation_messages_session_time",
        "conversation_messages",
        ["session_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "idx_conversation_messages_turn",
        "conversation_messages",
        ["turn_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_conversation_messages_turn", table_name="conversation_messages")
    op.drop_index("idx_conversation_messages_session_time", table_name="conversation_messages")
    op.drop_table("conversation_messages")

    op.drop_index("idx_conversation_turns_request", table_name="conversation_turns")
    op.drop_index("idx_conversation_turns_session_time", table_name="conversation_turns")
    op.drop_index("idx_conversation_turns_patient_time", table_name="conversation_turns")
    op.drop_table("conversation_turns")

    op.drop_index("idx_conversation_sessions_patient_time", table_name="conversation_sessions")
    op.drop_table("conversation_sessions")

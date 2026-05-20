"""add small talk response cache

Revision ID: 20260520_0004
Revises: 20260520_0003
Create Date: 2026-05-20 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260520_0004"
down_revision = "20260520_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute("""
        CREATE TABLE IF NOT EXISTS small_talk_response_cache (
            cache_id UUID PRIMARY KEY,
            query_text TEXT NOT NULL,
            normalized_query TEXT NOT NULL,
            normalized_query_hash TEXT NOT NULL,
            response_text TEXT NOT NULL,
            embedding vector(1024) NOT NULL,
            small_talk_type TEXT NOT NULL,
            intent TEXT NOT NULL,
            category TEXT NOT NULL,
            subcategory TEXT NOT NULL DEFAULT '',
            embedding_model TEXT NOT NULL,
            cache_version TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            expires_at TIMESTAMPTZ NOT NULL,
            hit_count INTEGER NOT NULL DEFAULT 0,
            last_hit_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ
        )
    """)

    op.create_index(
        "idx_small_talk_response_cache_lookup_meta",
        "small_talk_response_cache",
        ["small_talk_type", "embedding_model", "cache_version", "prompt_version"],
        unique=False,
    )
    op.create_index(
        "idx_small_talk_response_cache_active_expiry",
        "small_talk_response_cache",
        ["active", "expires_at"],
        unique=False,
    )
    op.create_index(
        "uq_small_talk_response_cache_identity",
        "small_talk_response_cache",
        ["normalized_query_hash", "small_talk_type", "embedding_model", "cache_version", "prompt_version"],
        unique=True,
    )
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_small_talk_response_cache_embedding
        ON small_talk_response_cache
        USING hnsw (embedding vector_cosine_ops)
    """)

    op.add_column(
        "conversation_turns",
        sa.Column("small_talk_cache_hit", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )
    op.add_column("conversation_turns", sa.Column("small_talk_cache_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("conversation_turns", sa.Column("small_talk_cache_score", sa.Float(), nullable=True))
    op.create_foreign_key(
        "fk_conversation_turns_small_talk_cache_id",
        "conversation_turns",
        "small_talk_response_cache",
        ["small_talk_cache_id"],
        ["cache_id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_conversation_turns_small_talk_cache_id",
        "conversation_turns",
        type_="foreignkey",
    )
    op.drop_column("conversation_turns", "small_talk_cache_score")
    op.drop_column("conversation_turns", "small_talk_cache_id")
    op.drop_column("conversation_turns", "small_talk_cache_hit")

    op.execute("DROP INDEX IF EXISTS idx_small_talk_response_cache_embedding")
    op.drop_index("uq_small_talk_response_cache_identity", table_name="small_talk_response_cache")
    op.drop_index("idx_small_talk_response_cache_active_expiry", table_name="small_talk_response_cache")
    op.drop_index("idx_small_talk_response_cache_lookup_meta", table_name="small_talk_response_cache")
    op.drop_table("small_talk_response_cache")

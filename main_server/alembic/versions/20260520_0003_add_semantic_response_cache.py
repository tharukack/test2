"""add semantic response cache

Revision ID: 20260520_0003
Revises: 20260409_0002
Create Date: 2026-05-20 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260520_0003"
down_revision = "20260409_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute("""
        CREATE TABLE IF NOT EXISTS semantic_response_cache (
            cache_id UUID PRIMARY KEY,
            normalized_query TEXT NOT NULL,
            normalized_query_hash TEXT NOT NULL,
            final_response_text TEXT NOT NULL,
            embedding vector(1024) NOT NULL,
            intent TEXT NOT NULL,
            category TEXT NOT NULL,
            subcategory TEXT NOT NULL DEFAULT '',
            kb_item_ids JSONB,
            embedding_model TEXT NOT NULL,
            cache_version TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            kb_version TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            expires_at TIMESTAMPTZ NOT NULL,
            hit_count INTEGER NOT NULL DEFAULT 0,
            last_hit_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ
        )
    """)

    op.create_index(
        "idx_semantic_response_cache_lookup_meta",
        "semantic_response_cache",
        [
            "intent",
            "category",
            "subcategory",
            "embedding_model",
            "cache_version",
            "prompt_version",
            "kb_version",
        ],
        unique=False,
    )
    op.create_index(
        "idx_semantic_response_cache_active_expiry",
        "semantic_response_cache",
        ["active", "expires_at"],
        unique=False,
    )
    op.create_index(
        "uq_semantic_response_cache_identity",
        "semantic_response_cache",
        [
            "normalized_query_hash",
            "intent",
            "category",
            "subcategory",
            "embedding_model",
            "cache_version",
            "prompt_version",
            "kb_version",
        ],
        unique=True,
    )
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_semantic_response_cache_embedding
        ON semantic_response_cache
        USING hnsw (embedding vector_cosine_ops)
    """)

    op.add_column(
        "conversation_turns",
        sa.Column("semantic_cache_hit", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
    )
    op.add_column("conversation_turns", sa.Column("semantic_cache_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("conversation_turns", sa.Column("semantic_cache_score", sa.Float(), nullable=True))
    op.create_foreign_key(
        "fk_conversation_turns_semantic_cache_id",
        "conversation_turns",
        "semantic_response_cache",
        ["semantic_cache_id"],
        ["cache_id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_conversation_turns_semantic_cache_id",
        "conversation_turns",
        type_="foreignkey",
    )
    op.drop_column("conversation_turns", "semantic_cache_score")
    op.drop_column("conversation_turns", "semantic_cache_id")
    op.drop_column("conversation_turns", "semantic_cache_hit")

    op.execute("DROP INDEX IF EXISTS idx_semantic_response_cache_embedding")
    op.drop_index("uq_semantic_response_cache_identity", table_name="semantic_response_cache")
    op.drop_index("idx_semantic_response_cache_active_expiry", table_name="semantic_response_cache")
    op.drop_index("idx_semantic_response_cache_lookup_meta", table_name="semantic_response_cache")
    op.drop_table("semantic_response_cache")

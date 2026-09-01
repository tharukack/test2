"""add persistent memory lifecycle and outbox

Revision ID: 20260831_0010
Revises: 20260619_0009
Create Date: 2026-08-31 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260831_0010"
down_revision = "20260619_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_patient_state",
        sa.Column("patient_id", sa.Text(), primary_key=True, nullable=False),
        sa.Column("bank_id", sa.Text(), nullable=False, unique=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("enrollment_end_date", sa.Date(), nullable=True),
        sa.Column("retention_until", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("bank_initialized", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("deletion_requested_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_deletion_attempt_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.CheckConstraint(
            "status IN ('active','blocked_missing_retention','deletion_pending','deleted')",
            name="ck_memory_patient_state_status",
        ),
    )
    op.create_index(
        "idx_memory_patient_state_retention",
        "memory_patient_state",
        ["status", "retention_until"],
    )

    op.create_table(
        "memory_outbox",
        sa.Column("outbox_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("patient_id", sa.Text(), nullable=False),
        sa.Column("bank_id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False, unique=True),
        sa.Column("operation_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("is_backfill", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("next_attempt_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("submitted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("deletion_requested_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["turn_id"], ["conversation_turns.turn_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["memory_patient_state.patient_id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "status IN ('pending','submitting','submitted','failed','delete_pending','cancelled')",
            name="ck_memory_outbox_status",
        ),
    )
    op.create_index(
        "idx_memory_outbox_dispatch",
        "memory_outbox",
        ["status", "next_attempt_at", "created_at"],
    )
    op.create_index("idx_memory_outbox_patient", "memory_outbox", ["patient_id", "status"])


def downgrade() -> None:
    op.drop_index("idx_memory_outbox_patient", table_name="memory_outbox")
    op.drop_index("idx_memory_outbox_dispatch", table_name="memory_outbox")
    op.drop_table("memory_outbox")
    op.drop_index("idx_memory_patient_state_retention", table_name="memory_patient_state")
    op.drop_table("memory_patient_state")

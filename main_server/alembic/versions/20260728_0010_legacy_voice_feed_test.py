"""legacy marker for the removed voice-feed test migration

Revision ID: 20260728_0010
Revises: 20260619_0009
Create Date: 2026-07-28 00:00:00

The original test migration is no longer part of Bugsy, but some databases
were already stamped with its revision ID. Keeping this no-op marker lets
those databases advance through the normal Alembic migration chain without
recreating the removed test schema on fresh installations.
"""
from __future__ import annotations


revision = "20260728_0010"
down_revision = "20260619_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

"""add personal WeChat channel state

Revision ID: c89e2b4a1740
Revises: 74d55af301c2
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c89e2b4a1740"
down_revision: str | None = "74d55af301c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "weixin_accounts",
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(256), nullable=True),
        sa.Column("cursor", sa.Text(), nullable=False, server_default=""),
        sa.Column("context_token", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="ready"),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id"),
    )
    op.create_index("ix_weixin_accounts_account_id", "weixin_accounts", ["account_id"])
    op.create_table(
        "weixin_messages",
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("message_id", sa.String(256), nullable=False),
        sa.Column("peer_id", sa.String(256), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "message_id", name="uq_weixin_account_message"),
    )
    op.create_index("ix_weixin_messages_account_id", "weixin_messages", ["account_id"])
    op.create_index("ix_weixin_messages_trace_id", "weixin_messages", ["trace_id"])


def downgrade() -> None:
    op.drop_table("weixin_messages")
    op.drop_table("weixin_accounts")

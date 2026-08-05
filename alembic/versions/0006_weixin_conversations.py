"""add persistent Weixin conversations

Revision ID: 8a1f59c8e120
Revises: c89e2b4a1740
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8a1f59c8e120"
down_revision: str | None = "c89e2b4a1740"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "weixin_conversations",
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("user_id", sa.String(256), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("account_id", "user_id", "status", "last_active_at"):
        op.create_index(
            f"ix_weixin_conversations_{column}", "weixin_conversations", [column]
        )
    op.create_table(
        "weixin_conversation_messages",
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["weixin_conversations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_weixin_conversation_messages_conversation_id",
        "weixin_conversation_messages",
        ["conversation_id"],
    )
    op.create_index(
        "ix_weixin_conversation_messages_trace_id",
        "weixin_conversation_messages",
        ["trace_id"],
    )


def downgrade() -> None:
    op.drop_table("weixin_conversation_messages")
    op.drop_table("weixin_conversations")

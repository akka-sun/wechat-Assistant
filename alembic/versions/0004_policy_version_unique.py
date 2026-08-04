"""enforce per-user policy versions

Revision ID: 74d55af301c2
Revises: 3b7d41ea28c9
Create Date: 2026-08-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "74d55af301c2"
down_revision: str | None = "3b7d41ea28c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_policy_user_version", "policy_versions", ["user_id", "version"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_policy_user_version", "policy_versions", type_="unique")

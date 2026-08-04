"""add governed skill proposal metadata

Revision ID: 3b7d41ea28c9
Revises: 9d1e9a8f6b20
Create Date: 2026-08-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b7d41ea28c9"
down_revision: str | None = "9d1e9a8f6b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("skill_versions", sa.Column("proposal_action", sa.String(16)))
    op.add_column("skill_versions", sa.Column("proposal_hash", sa.String(64)))
    op.add_column("skill_versions", sa.Column("proposal_reason", sa.Text()))
    op.create_index("ix_skill_versions_proposal_hash", "skill_versions", ["proposal_hash"])


def downgrade() -> None:
    op.drop_index("ix_skill_versions_proposal_hash", table_name="skill_versions")
    op.drop_column("skill_versions", "proposal_reason")
    op.drop_column("skill_versions", "proposal_hash")
    op.drop_column("skill_versions", "proposal_action")

"""Add disliked_foods and preferences_configured to users.

Revision ID: 0002_user_preferences
Revises: 0001_initial_schema
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_user_preferences"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB_COL = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("disliked_foods", JSONB_COL, nullable=False, server_default="[]")
        )
        batch_op.add_column(
            sa.Column(
                "preferences_configured",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("preferences_configured")
        batch_op.drop_column("disliked_foods")

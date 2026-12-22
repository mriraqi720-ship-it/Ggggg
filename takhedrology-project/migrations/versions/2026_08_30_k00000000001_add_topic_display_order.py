"""add topics.display_order for module-level SWAP reordering

Revision ID: k00000000001
Revises: j00000000001
Create Date: 2026-08-30
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "k00000000001"
down_revision = "j00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "topics",
        sa.Column(
            "display_order",
            sa.Integer(),
            server_default="0",
            nullable=False,
            comment="Manual sort order within the module",
        ),
    )


def downgrade() -> None:
    op.drop_column("topics", "display_order")

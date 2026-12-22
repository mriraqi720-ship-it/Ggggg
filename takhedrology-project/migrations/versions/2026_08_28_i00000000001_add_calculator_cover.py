"""add calculator_configs.cover_media_id for per-calculator cover images

Revision ID: i00000000001
Revises: h00000000001
Create Date: 2026-08-28
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "i00000000001"
down_revision = "h00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "calculator_configs",
        sa.Column(
            "cover_media_id",
            sa.Integer(),
            nullable=True,
            comment="Optional cover image (media row) shown when the calculator opens",
        ),
    )


def downgrade() -> None:
    op.drop_column("calculator_configs", "cover_media_id")
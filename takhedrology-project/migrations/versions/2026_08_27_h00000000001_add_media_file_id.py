"""add media.file_id for Telegram file reuse

Revision ID: h00000000001
Revises: g00000000001
Create Date: 2026-08-27
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "h00000000001"
down_revision = "g00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "media",
        sa.Column(
            "file_id",
            sa.String(length=500),
            nullable=True,
            comment="Telegram file_id for re-sending the media without the local file",
        ),
    )


def downgrade() -> None:
    op.drop_column("media", "file_id")

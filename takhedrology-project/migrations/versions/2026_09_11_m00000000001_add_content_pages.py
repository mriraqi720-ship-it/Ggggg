"""internal Topic pages — content_node_pages (0..n) within a Topic

Revision ID: m00000000001
Revises: l00000000001
Create Date: 2026-09-11
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "m00000000001"
down_revision = "l00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_node_pages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "content_node_id",
            sa.Integer(),
            sa.ForeignKey("content_nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rich_text", sa.Text(), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            onupdate=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Index("idx_cn_pages_node_order", "content_node_id", "display_order"),
        comment="Internal pages within ContentNode topics",
    )


def downgrade() -> None:
    op.drop_table("content_node_pages")
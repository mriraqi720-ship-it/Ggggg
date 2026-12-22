"""add section_media junction table for drug-section image carousel

Revision ID: c00000000001
Revises: 79495fb8ad13
Create Date: 2026-08-18
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "c00000000001"
down_revision = "79495fb8ad13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "section_media",
        sa.Column(
            "section_id",
            sa.Integer(),
            sa.ForeignKey("topic_sections.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "media_id",
            sa.Integer(),
            sa.ForeignKey("media.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default="0",
            comment="Sort order of image within the section",
        ),
        sa.UniqueConstraint(
            "section_id",
            "media_id",
            name="uq_section_media",
        ),
    )
    op.create_index(
        "ix_section_media_section_id",
        "section_media",
        ["section_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_section_media_section_id", table_name="section_media")
    op.drop_table("section_media")

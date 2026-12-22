"""add database-driven Airway CMS (sections, topics, media, references)

Revision ID: j00000000001
Revises: i00000000001
Create Date: 2026-08-30
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "j00000000001"
down_revision = "i00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "airway_sections",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
            comment="Whether the section is visible to users",
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Sort order for display",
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
        sa.CheckConstraint("LENGTH(name) >= 1", name="ck_airway_sections_name_min_length"),
        sa.Index("idx_airway_sections_order", "display_order"),
        sa.Index("idx_airway_sections_active", "is_active"),
        comment="Admin-managed Airway sections",
    )

    op.create_table(
        "airway_topics",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "section_id",
            sa.Integer(),
            sa.ForeignKey("airway_sections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("rich_text", sa.Text(), nullable=True),
        sa.Column(
            "is_published",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Published topics are visible to normal users",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
            comment="Whether the topic is enabled/disabled",
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Sort order within the section",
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
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_airway_topics_title_min_length"),
        sa.Index("idx_airway_topics_section", "section_id"),
        sa.Index("idx_airway_topics_section_order", "section_id", "display_order"),
        sa.Index("idx_airway_topics_section_status", "section_id", "is_published", "is_active"),
        comment="Admin-managed Airway topics",
    )

    op.create_table(
        "airway_media",
        sa.Column(
            "airway_topic_id",
            sa.Integer(),
            sa.ForeignKey("airway_topics.id", ondelete="CASCADE"),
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
            server_default=sa.text("0"),
            comment="Sort order within the topic",
        ),
        sa.Column(
            "is_cover",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Exactly one media item may be the cover image",
        ),
        comment="Junction table for airway_topics and media (reuses the media table)",
    )

    op.create_table(
        "airway_references",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "airway_topic_id",
            sa.Integer(),
            sa.ForeignKey("airway_topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("authors", sa.String(length=500), nullable=True),
        sa.Column("journal", sa.String(length=200), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("volume", sa.String(length=20), nullable=True),
        sa.Column("pages", sa.String(length=20), nullable=True),
        sa.Column("doi", sa.String(length=100), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
            comment="Sort order within the topic",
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
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_airway_references_title_min_length"),
        sa.Index("idx_airway_refs_topic_order", "airway_topic_id", "display_order"),
        sa.Index("idx_airway_refs_doi", "doi"),
        comment="Scientific references for airway topics",
    )


def downgrade() -> None:
    op.drop_table("airway_references")
    op.drop_table("airway_media")
    op.drop_table("airway_topics")
    op.drop_table("airway_sections")

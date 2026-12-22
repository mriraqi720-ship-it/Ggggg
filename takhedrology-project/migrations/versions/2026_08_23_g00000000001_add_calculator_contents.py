"""add calculator_contents table for editable result content

Revision ID: g00000000001
Revises: f00000000001
Create Date: 2026-08-23

Additive only: creates one new table, no existing tables or data are
touched. Downgrade drops only the new table.
"""

import sqlalchemy as sa
from alembic import op

revision = "g00000000001"
down_revision = "f00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calculator_contents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False,
                  comment="Unique identifier"),
        sa.Column("calculator_slug", sa.String(length=50), nullable=False,
                  comment="References a developer-defined calculator implementation"),
        sa.Column("lang", sa.String(length=8), nullable=False,
                  server_default=sa.text("'en'"),
                  comment="Locale code (en/ar)"),
        sa.Column("section_key", sa.String(length=50), nullable=False,
                  comment="Section identifier or reserved meta key (title/label)"),
        sa.Column("title", sa.String(length=255), nullable=True,
                  comment="Section heading / title / label text"),
        sa.Column("content", sa.Text(), nullable=True,
                  comment="Optional body prose (e.g. reference notes)"),
        sa.Column("position", sa.Integer(), nullable=False,
                  server_default=sa.text("0"),
                  comment="Display order among sections"),
        sa.Column("visible", sa.Boolean(), nullable=False,
                  server_default=sa.text("1"),
                  comment="Whether this row participates in rendering"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False,
                  comment="Record creation timestamp"),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False,
                  comment="Last modification timestamp"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "calculator_slug", "lang", "section_key",
            name="uq_calculator_content",
        ),
        comment="Editable calculator result content per locale",
    )
    op.create_index(
        "idx_calculator_content_lookup",
        "calculator_contents",
        ["calculator_slug", "lang"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "idx_calculator_content_lookup", table_name="calculator_contents"
    )
    op.drop_table("calculator_contents")

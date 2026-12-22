"""add calculator_configs table

Revision ID: d00000000001
Revises: c00000000001
Create Date: 2026-08-19

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = "d00000000001"
down_revision = "c00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calculator_configs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(50), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("slug", name="uq_calculator_config_slug"),
        sa.Index("idx_calc_config_slug", "slug", unique=True),
    )

    op.execute(
        "INSERT INTO calculator_configs (slug, enabled, display_order) VALUES "
        "('bmi', 1, 10), "
        "('map', 1, 20), "
        "('ett_length', 1, 30), "
        "('anion_gap', 1, 40), "
        "('ibw', 1, 50)"
    )


def downgrade() -> None:
    op.drop_table("calculator_configs")

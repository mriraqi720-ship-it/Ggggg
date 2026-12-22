"""add drug detail fields and media deleted_at

Revision ID: a0334fca3cf2
Revises: b00000000001
Create Date: 2026-07-19 18:05:39.884140

"""
from collections.abc import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a0334fca3cf2'
down_revision: Union[str, None] = 'b00000000001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """No-op: columns already included in initial_schema migration."""
    pass


def downgrade() -> None:
    """No-op: columns already included in initial_schema migration."""
    pass

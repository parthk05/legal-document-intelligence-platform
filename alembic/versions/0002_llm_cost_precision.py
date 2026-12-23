"""store llm call costs with 8 decimals

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """A call to a small model costs about $0.00006; 6 decimals rounded that by up to 1%."""
    op.alter_column(
        "llm_calls",
        "cost_usd",
        existing_type=sa.Numeric(12, 6),
        type_=sa.Numeric(14, 8),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "llm_calls",
        "cost_usd",
        existing_type=sa.Numeric(14, 8),
        type_=sa.Numeric(12, 6),
        existing_nullable=True,
    )

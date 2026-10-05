"""company overview snapshot (precomputed headline numbers for /overview)

Revision ID: c8d2e4f6a1b3
Revises: b7c1e2f3a4d5
Create Date: 2026-10-05 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c8d2e4f6a1b3"
down_revision: Union[str, Sequence[str], None] = "b7c1e2f3a4d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: existing companies get a snapshot on their next refresh;
    # until then /overview computes theirs from stored facts.
    op.add_column(
        "companies",
        sa.Column("overview", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("companies", "overview")

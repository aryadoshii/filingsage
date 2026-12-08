"""filing exhibit document (the earnings press release beside an 8-K)

Revision ID: d4a7b9c1e5f2
Revises: c8d2e4f6a1b3
Create Date: 2026-12-08 22:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4a7b9c1e5f2"
down_revision: Union[str, Sequence[str], None] = "c8d2e4f6a1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: existing 8-Ks get theirs from `cli backfill-exhibits`.
    op.add_column("filings", sa.Column("exhibit_document", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("filings", "exhibit_document")

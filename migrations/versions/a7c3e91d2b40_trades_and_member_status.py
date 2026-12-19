"""trades: what each member can make and what each order needs; member status (pending until her PIN)

Revision ID: a7c3e91d2b40
Revises: f0f652306776
Create Date: 2026-12-19 10:00:00

Existing members and orders become tailoring, the one product family of the pilot, and existing
members stay active.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c3e91d2b40'
down_revision: Union[str, Sequence[str], None] = 'f0f652306776'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('members', sa.Column('trades', sa.JSON(), server_default=sa.text('\'["tailoring"]\''), nullable=False))
    op.add_column('members', sa.Column('status', sa.String(), server_default='active', nullable=False))
    op.add_column('orders', sa.Column('trade', sa.String(), server_default='tailoring', nullable=False))


def downgrade() -> None:
    op.drop_column('orders', 'trade')
    op.drop_column('members', 'status')
    op.drop_column('members', 'trades')

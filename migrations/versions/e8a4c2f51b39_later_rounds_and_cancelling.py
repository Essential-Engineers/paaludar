"""Later rounds of an order, cancelling, and extra samples. Only adds: the release before it still runs on it.

Revision ID: e8a4c2f51b39
Revises: d7b3f1a86c20
Create Date: 2026-12-25 23:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e8a4c2f51b39'
down_revision: Union[str, Sequence[str], None] = 'd7b3f1a86c20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('orders', sa.Column('parent_id', sa.Integer(), nullable=True))
    op.add_column('orders', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('orders', sa.Column('cancelled_by', sa.String(), nullable=True))
    op.add_column('orders', sa.Column('cancel_reason', sa.String(), nullable=True))
    op.add_column('orders', sa.Column('cancel_kept', sa.BigInteger(), nullable=True))
    op.add_column('orders', sa.Column('extra_rounds', sa.Integer(), server_default=sa.text('0'), nullable=False))
    op.add_column('orders', sa.Column('extra_ask', sa.String(), nullable=True))
    op.create_index(op.f('ix_orders_parent_id'), 'orders', ['parent_id'], unique=False)
    op.create_foreign_key('orders_parent_id_fkey', 'orders', 'orders', ['parent_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('orders_parent_id_fkey', 'orders', type_='foreignkey')
    op.drop_index(op.f('ix_orders_parent_id'), table_name='orders')
    for name in ('extra_ask', 'extra_rounds', 'cancel_kept', 'cancel_reason', 'cancelled_by', 'cancelled_at', 'parent_id'):
        op.drop_column('orders', name)

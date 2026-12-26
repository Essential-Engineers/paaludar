"""Material bought by the federation, checks on the work, and buyers' reports. The release before it still runs on it.

Revision ID: 12db8a8ba21c
Revises: e8a4c2f51b39
Create Date: 2026-12-25 11:05:55.648454

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '12db8a8ba21c'
down_revision: Union[str, Sequence[str], None] = 'e8a4c2f51b39'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('buyer_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('pieces', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(), nullable=False),
    sa.Column('label', sa.String(), nullable=True),
    sa.Column('photo', sa.String(), nullable=True),
    sa.Column('answer', sa.String(), nullable=True),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_buyer_reports_order_id'), 'buyer_reports', ['order_id'], unique=False)
    op.create_table('dispatch_checks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.String(), nullable=False),
    sa.Column('looked_at', sa.Integer(), nullable=False),
    sa.Column('faulty', sa.JSON(), nullable=False),
    sa.Column('ok', sa.Boolean(), nullable=False),
    sa.Column('lot', sa.Integer(), nullable=False),
    sa.Column('note', sa.String(), nullable=True),
    sa.Column('checked_by', sa.String(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('fixed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['group_id'], ['groups.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_dispatch_checks_order_id'), 'dispatch_checks', ['order_id'], unique=False)
    op.create_table('materials',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('unit', sa.String(), nullable=False),
    sa.Column('per_piece', sa.Integer(), nullable=False),
    sa.Column('waste_bp', sa.Integer(), nullable=False),
    sa.Column('added_by', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('order_id', 'name')
    )
    op.create_index(op.f('ix_materials_order_id'), 'materials', ['order_id'], unique=False)
    op.create_table('material_moves',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('material_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('group_id', sa.String(), nullable=True),
    sa.Column('member_id', sa.String(), nullable=True),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.Column('good', sa.Integer(), nullable=True),
    sa.Column('cost', sa.BigInteger(), nullable=True),
    sa.Column('note', sa.String(), nullable=True),
    sa.Column('actor', sa.String(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['group_id'], ['groups.id'], ),
    sa.ForeignKeyConstraint(['material_id'], ['materials.id'], ),
    sa.ForeignKeyConstraint(['member_id'], ['members.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_material_moves_material_id'), 'material_moves', ['material_id'], unique=False)
    op.add_column('handovers', sa.Column('material_faults', sa.Integer(), server_default=sa.text('0'), nullable=False))
    op.add_column('orders', sa.Column('checked', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('quality_checks', sa.Column('kind', sa.String(), server_default='photo', nullable=False))
    op.add_column('quality_checks', sa.Column('pieces', sa.Integer(), server_default=sa.text('1'), nullable=False))
    op.add_column('quality_checks', sa.Column('faulty', sa.Integer(), server_default=sa.text('0'), nullable=False))
    op.alter_column('quality_checks', 'photo',
               existing_type=sa.VARCHAR(),
               nullable=True)


def downgrade() -> None:
    op.execute("UPDATE quality_checks SET photo = '' WHERE photo IS NULL")  # checks made in the hand have none
    op.alter_column('quality_checks', 'photo',
               existing_type=sa.VARCHAR(),
               nullable=False)
    op.drop_column('quality_checks', 'faulty')
    op.drop_column('quality_checks', 'pieces')
    op.drop_column('quality_checks', 'kind')
    op.drop_column('orders', 'checked')
    op.drop_column('handovers', 'material_faults')
    op.drop_index(op.f('ix_material_moves_material_id'), table_name='material_moves')
    op.drop_table('material_moves')
    op.drop_index(op.f('ix_materials_order_id'), table_name='materials')
    op.drop_table('materials')
    op.drop_index(op.f('ix_dispatch_checks_order_id'), table_name='dispatch_checks')
    op.drop_table('dispatch_checks')
    op.drop_index(op.f('ix_buyer_reports_order_id'), table_name='buyer_reports')
    op.drop_table('buyer_reports')

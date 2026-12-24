"""Buyer requests, offers, samples and federation listing. Only adds: the release before it still runs on it.

Revision ID: d7b3f1a86c20
Revises: c4e2a9f7d031
Create Date: 2026-12-23 20:01:59.023000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7b3f1a86c20'
down_revision: Union[str, Sequence[str], None] = 'c4e2a9f7d031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('switches',
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('on', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('name')
    )
    op.create_table('buyer_requests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(), nullable=False),
    sa.Column('federation_id', sa.String(), nullable=True),
    sa.Column('preferred_group', sa.String(), nullable=True),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('contact', sa.String(), nullable=True),
    sa.Column('organisation', sa.String(), nullable=True),
    sa.Column('phone', sa.String(), nullable=True),
    sa.Column('email', sa.String(), nullable=True),
    sa.Column('place', sa.String(), nullable=True),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('heard', sa.String(), nullable=True),
    sa.Column('state', sa.String(), nullable=False),
    sa.Column('district', sa.String(), nullable=False),
    sa.Column('product', sa.String(), nullable=False),
    sa.Column('trade', sa.String(), nullable=False),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('target_price', sa.BigInteger(), nullable=True),
    sa.Column('due', sa.Date(), nullable=False),
    sa.Column('sample', sa.String(), nullable=False),
    sa.Column('photos', sa.JSON(), nullable=False),
    sa.Column('called_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('called_by', sa.String(), nullable=True),
    sa.Column('call_note', sa.String(), nullable=True),
    sa.Column('reason', sa.String(), nullable=True),
    sa.Column('order_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['federation_id'], ['federations.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.ForeignKeyConstraint(['preferred_group'], ['groups.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('order_id'),
    sa.UniqueConstraint('token_hash')
    )
    op.create_index(op.f('ix_buyer_requests_federation_id'), 'buyer_requests', ['federation_id'], unique=False)
    op.create_index(op.f('ix_buyer_requests_phone'), 'buyer_requests', ['phone'], unique=False)
    op.create_table('group_briefs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.String(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('understood_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('question', sa.String(), nullable=True),
    sa.Column('answer', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['group_id'], ['groups.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('order_id', 'group_id')
    )
    op.create_table('sample_rounds',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('round', sa.Integer(), nullable=False),
    sa.Column('photo', sa.String(), nullable=False),
    sa.Column('by_hand', sa.Boolean(), nullable=False),
    sa.Column('note', sa.String(), nullable=True),
    sa.Column('sent_by', sa.String(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('approved', sa.Boolean(), nullable=True),
    sa.Column('answer', sa.String(), nullable=True),
    sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('order_id', 'round')
    )
    op.create_table('offers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('request_id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('sheet', sa.JSON(), nullable=False),
    sa.Column('material_per_piece', sa.BigInteger(), nullable=False),
    sa.Column('overhead_total', sa.BigInteger(), nullable=False),
    sa.Column('daily_wage', sa.BigInteger(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('agreed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['request_id'], ['buyer_requests.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('request_id', 'version')
    )
    op.add_column('federations', sa.Column('state', sa.String(), nullable=True))
    op.add_column('federations', sa.Column('district', sa.String(), nullable=True))
    op.add_column('federations', sa.Column('serves', sa.JSON(), server_default=sa.text("'[]'"), nullable=False))
    op.add_column('federations', sa.Column('listed', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('federations', sa.Column('paused', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('federations', 'paused')
    op.drop_column('federations', 'listed')
    op.drop_column('federations', 'serves')
    op.drop_column('federations', 'district')
    op.drop_column('federations', 'state')
    op.drop_table('offers')
    op.drop_table('sample_rounds')
    op.drop_table('group_briefs')
    op.drop_index(op.f('ix_buyer_requests_phone'), table_name='buyer_requests')
    op.drop_index(op.f('ix_buyer_requests_federation_id'), table_name='buyer_requests')
    op.drop_table('buyer_requests')
    op.drop_table('switches')

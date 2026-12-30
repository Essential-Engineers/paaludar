"""Encrypt bank accounts and UPI IDs, and tag them to find one shared by two members.

The release before this one can't read encrypted accounts: to go back to it, downgrade first.

Revision ID: 5e0d9b7a41c6
Revises: 12db8a8ba21c
Create Date: 2026-12-30 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from paaludar import vault

revision: str = '5e0d9b7a41c6'
down_revision: Union[str, Sequence[str], None] = '12db8a8ba21c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('members', sa.Column('account_tag', sa.String(), nullable=True))
    op.create_index(op.f('ix_members_account_tag'), 'members', ['account_tag'], unique=False)
    vault.reseal(op.get_bind())


def downgrade() -> None:
    vault.reseal(op.get_bind(), open_only=True)
    op.drop_index(op.f('ix_members_account_tag'), table_name='members')
    op.drop_column('members', 'account_tag')

"""Buyer tracking links: a private, read-only link per order for its buyer."""

from alembic import op
import sqlalchemy as sa

revision = "c4e2a9f7d031"
down_revision = "b81d95390ea6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "buyer_links",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_buyer_links_order_id"), "buyer_links", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_buyer_links_order_id"), table_name="buyer_links")
    op.drop_table("buyer_links")

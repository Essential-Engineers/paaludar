"""Reserve offers and reconciliation of existing short deliveries."""

from alembic import op
import sqlalchemy as sa

revision = "b81d95390ea6"
down_revision = "a7c3e91d2b40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("transfers", "from_member", nullable=True)
    op.add_column("transfers", sa.Column("reserve_pieces", sa.Integer()))
    op.create_check_constraint("transfer_source", "transfers",
        "(from_member IS NOT NULL AND reserve_pieces IS NULL) OR "
        "(from_member IS NULL AND reserve_pieces IS NOT NULL AND reserve_pieces BETWEEN 1 AND pieces)")
    op.execute("""
        UPDATE orders SET status = 'partial'
        WHERE status = 'delivered' AND quantity > COALESCE(
            (SELECT SUM(accepted) FROM deliveries WHERE order_id = orders.id), 0)
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM transfers WHERE from_member IS NULL)")):
        raise RuntimeError("Downgrading would lose reserve offers. Restore a pre-upgrade backup instead.")
    op.execute("UPDATE orders SET status = 'delivered' WHERE status = 'partial'")
    op.drop_constraint("transfer_source", "transfers", type_="check")
    op.drop_column("transfers", "reserve_pieces")
    op.alter_column("transfers", "from_member", nullable=False)

"""STOP applies to one seller. Rows without a seller still apply to everyone."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("dnd_suppression_pkey", "dnd_suppression")
    op.execute("ALTER TABLE dnd_suppression ADD COLUMN id bigserial PRIMARY KEY")
    op.add_column(
        "dnd_suppression",
        sa.Column("seller_id", UUID(as_uuid=True), sa.ForeignKey("sellers.id", ondelete="CASCADE")),
    )
    op.create_unique_constraint(
        "uq_dnd_suppression_phone_seller",
        "dnd_suppression",
        ["phone", "seller_id"],
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    # One row per phone again: keep the oldest, which then blocks every seller
    op.execute(
        "DELETE FROM dnd_suppression a USING dnd_suppression b "
        "WHERE a.phone = b.phone AND a.id > b.id"
    )
    op.drop_constraint("uq_dnd_suppression_phone_seller", "dnd_suppression")
    op.drop_column("dnd_suppression", "seller_id")
    op.drop_column("dnd_suppression", "id")
    op.create_primary_key("dnd_suppression_pkey", "dnd_suppression", ["phone"])

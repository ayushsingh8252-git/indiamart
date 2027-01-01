"""When a seller asked for deletion, and when they were last here."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sellers", sa.Column("deletion_requested_at", sa.DateTime(timezone=True)))
    op.add_column("sellers", sa.Column("last_seen_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("sellers", "last_seen_at")
    op.drop_column("sellers", "deletion_requested_at")

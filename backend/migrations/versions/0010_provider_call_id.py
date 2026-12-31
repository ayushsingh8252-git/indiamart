"""The phone provider's own number for each call."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("calls", sa.Column("provider_call_id", sa.Text))


def downgrade() -> None:
    op.drop_column("calls", "provider_call_id")

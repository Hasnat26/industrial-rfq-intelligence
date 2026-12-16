"""Add owner-side RFQ workflow and lock state."""

import sqlalchemy as sa
from alembic import op

revision = "p10owner001"
down_revision = "p9meta001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("procurement_packages") as batch:
        batch.add_column(
            sa.Column(
                "owner_rfq_workflow",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(
            sa.Column(
                "owner_rfq_locked",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("procurement_packages") as batch:
        batch.drop_column("owner_rfq_locked")
        batch.drop_column("owner_rfq_workflow")

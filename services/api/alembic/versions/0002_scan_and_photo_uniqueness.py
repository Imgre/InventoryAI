"""Persist scan idempotency keys and photo fingerprints."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_events", sa.Column("client_event_id", sa.Uuid(), nullable=True)
    )
    op.create_unique_constraint(
        "uq_audit_actor_client", "audit_events", ["actor_id", "client_event_id"]
    )
    op.add_column("captures", sa.Column("phash", sa.String(), nullable=True))
    op.add_column("captures", sa.Column("uniqueness", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("captures", "uniqueness")
    op.drop_column("captures", "phash")
    op.drop_constraint("uq_audit_actor_client", "audit_events", type_="unique")
    op.drop_column("audit_events", "client_event_id")

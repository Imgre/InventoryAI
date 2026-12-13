"""Separate registry permissions and record room transfers."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def roles(extra: str) -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_role", "users", f"role IN ('admin', 'inspector', 'reviewer'{extra})"
    )


def upgrade() -> None:
    roles(", 'registry_reader', 'registry_editor'")
    op.add_column(
        "assets", sa.Column("version", sa.Integer(), server_default="1", nullable=False)
    )
    op.create_table(
        "asset_movements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "asset_id",
            sa.Uuid(),
            sa.ForeignKey("assets.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("from_room_id", sa.Uuid(), sa.ForeignKey("rooms.id"), nullable=False),
        sa.Column("to_room_id", sa.Uuid(), sa.ForeignKey("rooms.id"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at_server", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    roles("")
    op.drop_table("asset_movements")
    op.drop_column("assets", "version")

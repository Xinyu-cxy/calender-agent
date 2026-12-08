"""track the user message that produced each pending change

Revision ID: c5e6f4a19b27
Revises: 97dcc32df500
Create Date: 2026-12-08 19:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5e6f4a19b27"
down_revision: str | Sequence[str] | None = "97dcc32df500"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pending_changes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("source_message_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_pending_changes_source_message_id_messages",
            "messages",
            ["source_message_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            batch_op.f("ix_pending_changes_source_message_id"),
            ["source_message_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("pending_changes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_pending_changes_source_message_id"))
        batch_op.drop_constraint(
            "fk_pending_changes_source_message_id_messages", type_="foreignkey"
        )
        batch_op.drop_column("source_message_id")

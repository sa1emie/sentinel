"""conversation_turns table for the SMS agent

Revision ID: b3e8c12d4f70
Revises: 9a1c2d4e5f60
Create Date: 2026-04-26 03:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b3e8c12d4f70"
down_revision: Union[str, Sequence[str], None] = "9a1c2d4e5f60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "conversation_turns",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("conversation_turns", schema=None) as batch_op:
        batch_op.create_index("ix_conversation_created", ["created_at"], unique=False)
        batch_op.create_index("ix_conversation_turns_phone", ["phone"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("conversation_turns", schema=None) as batch_op:
        batch_op.drop_index("ix_conversation_turns_phone")
        batch_op.drop_index("ix_conversation_created")
    op.drop_table("conversation_turns")

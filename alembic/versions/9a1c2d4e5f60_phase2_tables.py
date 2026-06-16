"""phase 2 tables: commitments, prayer_times, study_blocks, parse_log

Revision ID: 9a1c2d4e5f60
Revises: 2616d5b18c2c
Create Date: 2026-04-24 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9a1c2d4e5f60"
down_revision: Union[str, Sequence[str], None] = "2616d5b18c2c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "commitments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("dtstart", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("rrule", sa.Text(), nullable=True),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("commitments", schema=None) as batch_op:
        batch_op.create_index("ix_commitment_dtstart", ["dtstart"], unique=False)

    op.create_table(
        "prayer_times",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("date_local", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prayed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("method", sa.String(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("date_local", "name", name="uq_prayer_slot"),
    )
    with op.batch_alter_table("prayer_times", schema=None) as batch_op:
        batch_op.create_index("ix_prayer_at", ["at"], unique=False)

    op.create_table(
        "study_blocks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=True),
        sa.Column("target_type", sa.String(length=32), nullable=True),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("study_blocks", schema=None) as batch_op:
        batch_op.create_index("ix_study_block_start", ["start_at"], unique=False)

    op.create_table(
        "parse_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_path", sa.String(length=1024), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("parse_log", schema=None) as batch_op:
        batch_op.create_index("ix_parse_log_created", ["created_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("parse_log", schema=None) as batch_op:
        batch_op.drop_index("ix_parse_log_created")
    op.drop_table("parse_log")

    with op.batch_alter_table("study_blocks", schema=None) as batch_op:
        batch_op.drop_index("ix_study_block_start")
    op.drop_table("study_blocks")

    with op.batch_alter_table("prayer_times", schema=None) as batch_op:
        batch_op.drop_index("ix_prayer_at")
    op.drop_table("prayer_times")

    with op.batch_alter_table("commitments", schema=None) as batch_op:
        batch_op.drop_index("ix_commitment_dtstart")
    op.drop_table("commitments")

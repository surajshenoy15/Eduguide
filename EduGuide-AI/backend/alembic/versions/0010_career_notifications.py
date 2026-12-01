
"""Add opt-in career updates.

Revision ID: 0010_career_notifications
Revises: 0009_candidate_admission
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_career_notifications"
down_revision = "0009_candidate_admission"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "career_update_preferences",
        sa.Column(
            "user_id", sa.String(40),
            sa.ForeignKey("users.id"),
            primary_key=True
        ),
        sa.Column(
            "enabled", sa.Boolean(),
            nullable=False
        ),
        sa.Column(
            "domains", sa.JSON(),
            nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False
        )
    )

    op.create_table(
        "career_updates",
        sa.Column(
            "user_id", sa.String(40),
            sa.ForeignKey("users.id"),
            primary_key=True
        ),
        sa.Column(
            "evidence_id", sa.String(64),
            primary_key=True
        ),
        sa.Column(
            "snapshot_id", sa.String(64),
            nullable=False
        ),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("provider", sa.String(150), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("source_date", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False
        )
    )


def downgrade():

    raise RuntimeError(
        "Career notification downgrade would delete "
        "student preferences and history. "
        "Use a separately authorized migration."
    )

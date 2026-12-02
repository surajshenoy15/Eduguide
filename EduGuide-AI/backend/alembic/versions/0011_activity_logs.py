"""Platform activity log (requests and named events) for the admin console.

Revision ID: 0011_activity_logs
Revises: 0010_career_notifications
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_activity_logs"
down_revision = "0010_career_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "activity_logs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("event", sa.String(80), nullable=False),
        sa.Column("message", sa.String(300), nullable=False, server_default=""),
        sa.Column("actor_id", sa.String(40), nullable=True),
        sa.Column("actor_email", sa.String(254), nullable=True),
        sa.Column("actor_role", sa.String(30), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("method", sa.String(10), nullable=True),
        sa.Column("path", sa.String(300), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("request_id", sa.String(40), nullable=True),
        sa.Column("resource", sa.String(150), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    for column in ("created_at", "level", "category", "event", "actor_id", "request_id"):
        op.create_index(f"ix_activity_logs_{column}", "activity_logs", [column])


def downgrade():
    for column in ("created_at", "level", "category", "event", "actor_id", "request_id"):
        op.drop_index(f"ix_activity_logs_{column}", table_name="activity_logs")
    op.drop_table("activity_logs")

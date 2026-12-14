"""Staff roles and controls, live pricing, refunds and a full payment trail.

Additive only: existing rows keep working (new columns are nullable or have defaults).

Revision ID: 0012_admin_controls
Revises: 0011_activity_logs
"""

from alembic import op
import sqlalchemy as sa

revision = "0012_admin_controls"
down_revision = "0011_activity_logs"
branch_labels = None
depends_on = None

NEW_TABLES = ("refunds", "payment_events", "app_settings")


def upgrade():
    op.add_column("users", sa.Column("name", sa.String(120), nullable=True))
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("permissions", sa.JSON(), nullable=True))
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("created_by", sa.String(40), nullable=True))
    op.add_column("users", sa.Column("last_login", sa.JSON(), nullable=True))

    op.add_column("payments", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("refunded_paise", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("payments", sa.Column("method", sa.String(60), nullable=True))
    op.add_column("payments", sa.Column("bank_reference", sa.String(120), nullable=True))
    op.add_column("payments", sa.Column("gateway", sa.JSON(), nullable=True))

    op.add_column("activity_logs", sa.Column("device", sa.String(120), nullable=True))
    op.add_column("activity_logs", sa.Column("location", sa.String(160), nullable=True))

    op.create_table(
        "refunds",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("payment_id", sa.String(40), sa.ForeignKey("payments.id"), nullable=False, index=True),
        sa.Column("refund_id", sa.String(60), nullable=False, unique=True),
        sa.Column("cf_refund_id", sa.String(100), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("close_report", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("initiated_by", sa.String(40), nullable=False),
        sa.Column("message", sa.String(300), nullable=True),
        sa.Column("gateway", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "payment_events",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("payment_id", sa.String(40), sa.ForeignKey("payments.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event", sa.String(60), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=True),
        sa.Column("message", sa.String(300), nullable=False, server_default=""),
        sa.Column("actor_id", sa.String(40), nullable=True),
        sa.Column("actor_email", sa.String(254), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("device", sa.String(120), nullable=True),
        sa.Column("location", sa.String(160), nullable=True),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("request_id", sa.String(40), nullable=True),
        sa.Column("data", sa.JSON(), nullable=True),
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(40), nullable=True),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Supabase publishes the public schema over its REST API. With row level security on and no
        # policy, only this app (the table owner) can reach payment data.
        for table in NEW_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade():
    for table in NEW_TABLES:
        op.drop_table(table)
    for column in ("device", "location"):
        op.drop_column("activity_logs", column)
    for column in ("paid_at", "refunded_paise", "method", "bank_reference", "gateway"):
        op.drop_column("payments", column)
    for column in ("name", "is_active", "permissions", "token_version", "created_by", "last_login"):
        op.drop_column("users", column)

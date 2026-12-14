"""Separate student and staff accounts for one email, and sessions kept on the server.

No rows are changed. The email index stops being unique on its own; instead an email can have at most one
student account and at most one staff account. Everyone signs in once more after this release.

Revision ID: 0013_separate_sessions
Revises: 0012_admin_controls
"""

from alembic import op
import sqlalchemy as sa

revision = "0013_separate_sessions"
down_revision = "0012_admin_controls"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index("ix_users_email", table_name="users")
    op.create_index("ix_users_email", "users", ["email"])
    for name, rule in (("uq_users_student_email", "role = 'student'"), ("uq_users_staff_email", "role <> 'student'")):
        op.create_index(name, "users", ["email"], unique=True, postgresql_where=sa.text(rule), sqlite_where=sa.text(rule))
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_reason", sa.String(40), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("device", sa.String(120), nullable=True),
        sa.Column("location", sa.String(160), nullable=True),
        sa.Column("user_agent", sa.String(300), nullable=True),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_token_hash", "user_sessions", ["token_hash"], unique=True)
    if op.get_bind().dialect.name == "postgresql":
        # Nothing but this API may read sessions (Supabase also exposes tables through its own API).
        op.execute("ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY")


def downgrade():
    op.drop_table("user_sessions")
    op.drop_index("uq_users_staff_email", table_name="users")
    op.drop_index("uq_users_student_email", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.create_index("ix_users_email", "users", ["email"], unique=True)

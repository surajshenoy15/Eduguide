
"""Initial EduGuide schema - frozen historical revision.

Future model changes must be introduced by new migrations.
Do not import application ORM metadata in this revision.
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "users",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("email", sa.String(250), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_users_email",
        "users",
        ["email"],
        unique=True
    )

    op.create_table(
        "data_imports",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("filename", sa.String(250), nullable=False),
        sa.Column("object_key", sa.String(350), nullable=True),
        sa.Column("status", sa.String(25), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column(
            "uploaded_by",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "predictions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("exam", sa.String(10), nullable=False),

        # Revision 0007 changes this to NUMERIC(14,6).
        sa.Column("rank", sa.Integer(), nullable=False),

        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("interests", sa.JSON(), nullable=False),
        sa.Column("location", sa.String(120), nullable=False),
        sa.Column("budget", sa.String(40), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_predictions_user_id",
        "predictions",
        ["user_id"]
    )

    op.create_table(
        "payments",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "prediction_id",
            sa.String(40),
            sa.ForeignKey("predictions.id"),
            nullable=False
        ),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("order_id", sa.String(70), nullable=False),
        sa.Column("cf_payment_id", sa.String(100), nullable=True),
        sa.Column("payment_session_id", sa.String(1500), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("payer_phone", sa.String(10), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_payments_prediction_id",
        "payments",
        ["prediction_id"]
    )

    op.create_index(
        "ix_payments_user_id",
        "payments",
        ["user_id"]
    )

    op.create_index(
        "ix_payments_order_id",
        "payments",
        ["order_id"],
        unique=True
    )

    op.create_table(
        "cutoffs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "import_id",
            sa.String(40),
            sa.ForeignKey("data_imports.id"),
            nullable=False
        ),
        sa.Column("exam", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("round", sa.String(30), nullable=False),
        sa.Column("college_code", sa.String(30), nullable=False),
        sa.Column("college", sa.String(200), nullable=False),
        sa.Column("branch_code", sa.String(30), nullable=False),
        sa.Column("branch", sa.String(150), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("closing_rank", sa.Integer(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),

        sa.UniqueConstraint(
            "exam",
            "year",
            "round",
            "college_code",
            "branch_code",
            "category",
            name="uq_cutoff_record"
        )
    )

    op.create_index(
        "ix_cutoffs_exam",
        "cutoffs",
        ["exam"]
    )

    op.create_table(
        "trends",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("technology", sa.String(180), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("branches", sa.JSON(), nullable=False),
        sa.Column("source_url", sa.String(600), nullable=False),
        sa.Column("evidence_date", sa.String(24), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),

        sa.UniqueConstraint("technology")
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("actor_id", sa.String(40), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource", sa.String(150), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_audit_logs_actor_id",
        "audit_logs",
        ["actor_id"]
    )


def downgrade():

    for table in (
        "audit_logs",
        "trends",
        "cutoffs",
        "payments",
        "predictions",
        "data_imports",
        "users"
    ):
        op.drop_table(table)

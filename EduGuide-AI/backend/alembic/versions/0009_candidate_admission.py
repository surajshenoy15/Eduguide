
"""Store unapproved candidate data separately from published admission data."""

from alembic import op
import sqlalchemy as sa

revision = "0009_candidate_admission"
down_revision = "0008_student_admission_scope"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "candidate_admission_sources",
        sa.Column("slot", sa.String(80), primary_key=True),
        sa.Column("exam", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("quota", sa.String(30), nullable=False),
        sa.Column("csv_sha256", sa.String(64), nullable=False),
        sa.Column("document_stage", sa.String(80), nullable=False),
        sa.Column("manifest_data", sa.JSON(), nullable=False)
    )

    op.create_table(
        "candidate_admission_records",
        sa.Column(
            "slot", sa.String(80),
            sa.ForeignKey("candidate_admission_sources.slot"),
            primary_key=True
        ),
        sa.Column("programme_id", sa.String(64), primary_key=True),
        sa.Column("category", sa.String(30), primary_key=True),
        sa.Column("closing_rank", sa.Numeric(14,6), nullable=False),
        sa.Column("csv_record_number", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "slot", "csv_record_number",
            name="uq_candidate_csv_record"
        )
    )


def downgrade():
    raise RuntimeError(
        "Restore an approved backup instead of deleting candidate evidence."
    )

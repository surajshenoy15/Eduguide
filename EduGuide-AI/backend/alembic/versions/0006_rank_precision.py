"""Preserve exact KCET fractional closing ranks."""

from alembic import op
import sqlalchemy as sa

revision = "0006_rank_precision"
down_revision = "0005_mentor_mvp"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "admission_cutoffs",
        "closing_rank",
        existing_type=sa.Numeric(12, 1),
        type_=sa.Numeric(14, 6),
        existing_nullable=False
    )


def downgrade():
    raise RuntimeError(
        "Automatic downgrade would risk rank precision loss. "
        "Use an approved database recovery procedure."
    )

"""Add verified, versioned admission sources without altering legacy cutoffs.

Revision ID: 0002_verified_admission
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
revision = '0002_verified_admission'
down_revision = '0001_initial'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        'admission_sources',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('import_id', sa.String(40), sa.ForeignKey('data_imports.id'), nullable=False),
        sa.Column('upload_sha256', sa.String(64), nullable=False),
        sa.Column('exam', sa.String(10), nullable=False),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('round', sa.String(40), nullable=False),
        sa.Column('quota', sa.String(30), nullable=False),
        sa.Column('official_url', sa.String(1000), nullable=True),
        sa.Column('document_sha256', sa.String(64), nullable=True),
        sa.Column('publication_date', sa.String(10), nullable=True),
        sa.Column('review_notes', sa.Text(), nullable=True),
        sa.Column('reviewed_by', sa.String(40), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(24), nullable=False),
        sa.Column('is_current', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('import_id', name='uq_admission_source_import')
    )
    op.create_index('ix_admission_source_dataset', 'admission_sources', ['exam','year','round','quota','is_current'])
    op.create_table(
        'admission_cutoffs',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('source_id', sa.String(40), sa.ForeignKey('admission_sources.id'), nullable=False),
        sa.Column('college_code', sa.String(30), nullable=False),
        sa.Column('college', sa.String(200), nullable=False),
        sa.Column('branch_code', sa.String(30), nullable=False),
        sa.Column('branch', sa.String(150), nullable=False),
        sa.Column('category', sa.String(30), nullable=False),
        sa.Column('closing_rank', sa.Numeric(12, 1), nullable=False),
        sa.UniqueConstraint('source_id','college_code','branch_code','category',name='uq_admission_source_record')
    )
    op.create_index('ix_admission_cutoffs_source', 'admission_cutoffs', ['source_id'])
    op.create_index('ix_admission_cutoffs_category', 'admission_cutoffs', ['category'])

def downgrade():
    # Deliberately refuse destructive rollback: new tables contain source history.
    raise RuntimeError('Do not downgrade verified admission data automatically. Restore from an approved database backup.')

"""Add vetted mentor profiles, private proof, slots, requests, feedback and email outbox.

Revision ID: 0005_mentor_mvp
Revises: 0004_chat_sessions
"""
from alembic import op
import sqlalchemy as sa

revision = '0005_mentor_mvp'
down_revision = '0004_chat_sessions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('mentor_profiles',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('user_id',sa.String(40),sa.ForeignKey('users.id'),nullable=False,unique=True),
        sa.Column('display_name',sa.String(100),nullable=False),
        sa.Column('college',sa.String(160),nullable=False),
        sa.Column('branch',sa.String(120),nullable=False),
        sa.Column('bio',sa.Text(),nullable=False),
        sa.Column('expertise',sa.JSON(),nullable=False),
        sa.Column('languages',sa.JSON(),nullable=False),
        sa.Column('verification_status',sa.String(20),nullable=False),
        sa.Column('active',sa.Boolean(),nullable=False),
        sa.Column('verified_by',sa.String(40),sa.ForeignKey('users.id')),
        sa.Column('verified_at',sa.DateTime(timezone=True)),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_mentor_profiles_user_id','mentor_profiles',['user_id'])
    op.create_table('mentor_evidence',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('mentor_id',sa.String(40),sa.ForeignKey('mentor_profiles.id'),nullable=False),
        sa.Column('object_key',sa.String(350),nullable=False),
        sa.Column('sha256',sa.String(64),nullable=False),
        sa.Column('media_type',sa.String(80),nullable=False),
        sa.Column('uploaded_by',sa.String(40),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('verified_by',sa.String(40),sa.ForeignKey('users.id')),
        sa.Column('verified_at',sa.DateTime(timezone=True)),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_mentor_evidence_mentor_id','mentor_evidence',['mentor_id'])
    op.create_table('mentor_availability',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('mentor_id',sa.String(40),sa.ForeignKey('mentor_profiles.id'),nullable=False),
        sa.Column('starts_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('ends_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('timezone',sa.String(40),nullable=False),
        sa.Column('status',sa.String(16),nullable=False),
        sa.UniqueConstraint('mentor_id','starts_at','ends_at',name='uq_mentor_time_slot'))
    op.create_index('ix_mentor_availability_mentor_id','mentor_availability',['mentor_id'])
    op.create_index('ix_mentor_availability_starts_at','mentor_availability',['starts_at'])
    op.create_table('mentor_requests',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('student_id',sa.String(40),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('mentor_id',sa.String(40),sa.ForeignKey('mentor_profiles.id'),nullable=False),
        sa.Column('slot_id',sa.String(40),sa.ForeignKey('mentor_availability.id'),nullable=False),
        sa.Column('report_id',sa.String(40),sa.ForeignKey('predictions.id')),
        sa.Column('topic',sa.String(140),nullable=False),
        sa.Column('note',sa.Text(),nullable=False),
        sa.Column('share_report_consent',sa.Boolean(),nullable=False),
        sa.Column('status',sa.String(20),nullable=False),
        sa.Column('meeting_url',sa.String(900)),
        sa.Column('status_reason',sa.String(500)),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False))
    for col in ('student_id','mentor_id','slot_id','status'):
        op.create_index('ix_mentor_requests_'+col,'mentor_requests',[col])
    op.create_table('mentor_request_events',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('request_id',sa.String(40),sa.ForeignKey('mentor_requests.id'),nullable=False),
        sa.Column('actor_id',sa.String(40),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('previous_status',sa.String(20)),
        sa.Column('next_status',sa.String(20),nullable=False),
        sa.Column('reason',sa.String(500),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_mentor_request_events_request_id','mentor_request_events',['request_id'])
    op.create_table('mentor_reviews',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('request_id',sa.String(40),sa.ForeignKey('mentor_requests.id'),nullable=False,unique=True),
        sa.Column('student_id',sa.String(40),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('rating',sa.Integer(),nullable=False),
        sa.Column('feedback',sa.Text(),nullable=False),
        sa.Column('complaint',sa.Boolean(),nullable=False),
        sa.Column('moderation_status',sa.String(20),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_mentor_reviews_student_id','mentor_reviews',['student_id'])
    op.create_table('mentor_notifications',
        sa.Column('id',sa.String(40),primary_key=True),
        sa.Column('request_id',sa.String(40),sa.ForeignKey('mentor_requests.id'),nullable=False),
        sa.Column('user_id',sa.String(40),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('event',sa.String(40),nullable=False),
        sa.Column('status',sa.String(16),nullable=False),
        sa.Column('attempts',sa.Integer(),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_mentor_notifications_request_id','mentor_notifications',['request_id'])
    op.create_index('ix_mentor_notifications_status','mentor_notifications',['status'])


def downgrade():
    raise RuntimeError('Mentor and student records cannot be dropped automatically; restore an approved backup.')

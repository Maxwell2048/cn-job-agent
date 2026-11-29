"""When a collected posting was last listed by its site, and when its JD text last changed.

Revision ID: 0004_seen_and_changed
Revises: 0003_collection
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_seen_and_changed"
down_revision = "0003_collection"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("job_postings", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("job_postings", sa.Column("jd_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_job_postings_last_seen_at", "job_postings", ["last_seen_at"])


def downgrade():
    op.drop_index("ix_job_postings_last_seen_at", "job_postings")
    op.drop_column("job_postings", "jd_changed_at")
    op.drop_column("job_postings", "last_seen_at")

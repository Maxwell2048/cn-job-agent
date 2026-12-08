"""Recruiting sites found by the campus-source discovery skill.

Revision ID: 0007_job_sources
Revises: 0006_profile_rules
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = "0007_job_sources"
down_revision = "0006_profile_rules"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_sources",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.String(64), nullable=False, unique=True),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("base_url", sa.String(300), nullable=False),
        sa.Column("tenant", sa.String(100), nullable=False, server_default=""),
        sa.Column("company_key", sa.String(64), nullable=False),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("channels", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("fields", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("counts", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("site_title", sa.String(200), nullable=False, server_default=""),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("found_by", sa.String(40), nullable=False, server_default=""),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_job_sources_company_key", "job_sources", ["company_key"])
    op.create_index("ix_job_sources_status", "job_sources", ["status"])


def downgrade():
    op.drop_table("job_sources")

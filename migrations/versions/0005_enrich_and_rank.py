"""What `cn-agent enrich` reads out of each JD, and what `cn-agent rank` concludes from it.

Existing postings get the empty values (no salary, degree 0, no skills, not
ranked) until enrich runs over them.

Revision ID: 0005_enrich_and_rank
Revises: 0004_seen_and_changed
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_enrich_and_rank"
down_revision = "0004_seen_and_changed"
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column("title_norm", sa.Text, nullable=False, server_default=""),
    sa.Column("salary_raw", sa.String(200), nullable=False, server_default=""),
    sa.Column("salary_min", sa.Float, nullable=True),
    sa.Column("salary_max", sa.Float, nullable=True),
    sa.Column("salary_months", sa.Integer, nullable=False, server_default="12"),
    sa.Column("exp_min", sa.Float, nullable=True),
    sa.Column("exp_max", sa.Float, nullable=True),
    sa.Column("degree_label", sa.String(20), nullable=False, server_default=""),
    sa.Column("degree_rank", sa.Integer, nullable=False, server_default="0"),
    sa.Column("skills", sa.JSON, nullable=False, server_default="[]"),
    sa.Column("fingerprint", sa.String(32), nullable=False, server_default=""),
    sa.Column("dup_of", sa.Integer, nullable=True),
    sa.Column("fit_score", sa.Integer, nullable=True),
    sa.Column("tier", sa.String(16), nullable=False, server_default=""),
    sa.Column("gap_hints", sa.JSON, nullable=False, server_default="[]"),
    sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True),
]
INDEXED = ["fingerprint", "dup_of", "fit_score"]


def upgrade():
    for column in COLUMNS:
        op.add_column("job_postings", column)
    for name in INDEXED:
        op.create_index(f"ix_job_postings_{name}", "job_postings", [name])


def downgrade():
    for name in reversed(INDEXED):
        op.drop_index(f"ix_job_postings_{name}", "job_postings")
    for column in reversed(COLUMNS):
        op.drop_column("job_postings", column.name)

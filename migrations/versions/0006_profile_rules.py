"""The job seeker's own collection and materials rules move from the code into the search profile.

exclude_titles   [{word, unless}]  titles the rules mode does not keep (role types the seeker does not want)
materials_omit   [{words, reason}] what the resume materials never claim

Existing profiles get empty lists: nothing is excluded until the profile says so.

Revision ID: 0006_profile_rules
Revises: 0005_enrich_and_rank
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_profile_rules"
down_revision = "0005_enrich_and_rank"
branch_labels = None
depends_on = None

COLUMNS = [
    sa.Column("exclude_titles", sa.JSON, nullable=False, server_default="[]"),
    sa.Column("materials_omit", sa.JSON, nullable=False, server_default="[]"),
]


def upgrade():
    for column in COLUMNS:
        op.add_column("search_profiles", column)


def downgrade():
    for column in reversed(COLUMNS):
        op.drop_column("search_profiles", column.name)

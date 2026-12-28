"""Questions a company asked at a drive here: questions get a company, round, source and date; applications
remember when the students were asked for them

Revision ID: 0003_company_questions
Revises: 0002_companies
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_company_questions"
down_revision = "0002_companies"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("questions", sa.Column("company_id", sa.Integer(), nullable=True))
    op.add_column("questions", sa.Column("round", sa.String(length=30), nullable=True))
    op.add_column("questions", sa.Column("source", sa.String(length=200), nullable=True))
    op.add_column("questions", sa.Column("asked_on", sa.Date(), nullable=True))
    op.create_index("ix_questions_company_id", "questions", ["company_id"])
    op.create_foreign_key(
        "fk_questions_company_id_companies", "questions", "companies", ["company_id"], ["id"], ondelete="SET NULL"
    )
    op.add_column("applications", sa.Column("questions_asked_at", sa.DateTime(), nullable=True))


def downgrade():
    op.drop_column("applications", "questions_asked_at")
    op.drop_constraint("fk_questions_company_id_companies", "questions", type_="foreignkey")
    op.drop_index("ix_questions_company_id", table_name="questions")
    for col in ("asked_on", "source", "round", "company_id"):
        op.drop_column("questions", col)

"""Store verified posting text and versioned ranking evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0004_job_evaluations"
down_revision = "0003_job_discovery"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", sa.Column("posting_text", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("posting_fetched_at", sa.DateTime(), nullable=True))
    op.create_table(
        "job_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cache_key", sa.String(64), nullable=False),
        sa.Column("profile_fingerprint", sa.String(64), nullable=False),
        sa.Column("posting_fingerprint", sa.String(64), nullable=False),
        sa.Column("rubric_fingerprint", sa.String(64), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("evaluator_version", sa.String(40), nullable=False),
        sa.Column("technical", sa.Integer(), nullable=False),
        sa.Column("experience", sa.Integer(), nullable=False),
        sa.Column("behavioral", sa.Integer(), nullable=False),
        sa.Column("career", sa.Integer(), nullable=False),
        sa.Column("overall", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("eligibility_gate", sa.String(20), nullable=False),
        sa.Column("eligibility_note", sa.Text(), nullable=False),
        sa.Column("location_verdict", sa.String(20), nullable=False),
        sa.Column("location_note", sa.Text(), nullable=False),
        sa.Column("language_gate", sa.String(20), nullable=False),
        sa.Column("language_note", sa.Text(), nullable=False),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("strengths", sa.JSON(), nullable=False),
        sa.Column("gaps", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("guard", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("job_id", "cache_key", name="uq_job_evaluation_cache"),
    )
    op.create_index("ix_job_evaluations_job_id", "job_evaluations", ["job_id"])
    op.create_index("ix_job_evaluations_job_created", "job_evaluations", ["job_id", "created_at"])


def downgrade():
    op.drop_index("ix_job_evaluations_job_created", table_name="job_evaluations")
    op.drop_index("ix_job_evaluations_job_id", table_name="job_evaluations")
    op.drop_table("job_evaluations")
    op.drop_column("jobs", "posting_fetched_at")
    op.drop_column("jobs", "posting_text")

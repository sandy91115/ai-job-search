"""Job source metadata and discovery run history."""

import sqlalchemy as sa
from alembic import op

revision = "0003_job_discovery"
down_revision = "0002_resumes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", sa.Column("location", sa.String(300), nullable=True))
    op.add_column("jobs", sa.Column("posted_date", sa.Date(), nullable=True))
    op.add_column("jobs", sa.Column("deadline", sa.Date(), nullable=True))
    op.add_column("jobs", sa.Column("employment_type", sa.String(20), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("source_portal", sa.String(100), nullable=False, server_default="legacy"),
    )
    op.add_column(
        "jobs",
        sa.Column("source_kind", sa.String(20), nullable=False, server_default="legacy"),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "first_seen",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.add_column(
        "jobs",
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
    )
    op.create_index("ix_jobs_posted_date", "jobs", ["posted_date"])
    op.create_index("ix_jobs_location", "jobs", ["location"])
    op.create_index("ix_jobs_status", "jobs", ["status"])

    op.create_table(
        "job_source_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_name", sa.String(100), nullable=False),
        sa.Column("query", sa.String(512), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("added_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("filtered_count", sa.Integer(), nullable=False),
        sa.Column("invalid_count", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(160)),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index("ix_job_source_runs_status", "job_source_runs", ["status"])


def downgrade():
    op.drop_index("ix_job_source_runs_status", table_name="job_source_runs")
    op.drop_table("job_source_runs")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_index("ix_jobs_location", table_name="jobs")
    op.drop_index("ix_jobs_posted_date", table_name="jobs")
    for column in (
        "status",
        "first_seen",
        "source_kind",
        "source_portal",
        "employment_type",
        "deadline",
        "posted_date",
        "location",
    ):
        op.drop_column("jobs", column)

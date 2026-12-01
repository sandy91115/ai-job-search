"""Initial candidate snapshots, jobs, and application records."""

import sqlalchemy as sa
from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "candidates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False, unique=True),
        sa.Column("profile_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("canonical_key", sa.String(512), nullable=False, unique=True),
        sa.Column("company", sa.String(300), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_jobs_company_title",
        "jobs",
        ["company", "title"],
        mysql_length={"company": 191, "title": 191},
    )
    op.create_table(
        "applications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(36),
            sa.ForeignKey("candidates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "job_id", sa.String(36), sa.ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum(
                "drafted",
                "applied",
                "interview",
                "offer",
                "hired",
                "rejected",
                "no_response",
                "offer_declined",
                "withdrawn",
                name="application_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("applied_at", sa.DateTime()),
        sa.Column("followup_at", sa.DateTime()),
    )
    for column in ("candidate_id", "job_id", "status"):
        op.create_index(f"ix_applications_{column}", "applications", [column])


def downgrade():
    # Available to Alembic for development; the user CLI exposes no destructive downgrade.
    op.drop_table("applications")
    op.drop_table("jobs")
    op.drop_table("candidates")

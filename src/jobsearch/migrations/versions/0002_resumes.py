"""Versioned source documents for approved candidate profile snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0002_resumes"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "candidate_profile_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(36),
            sa.ForeignKey("candidates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("profile_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("candidate_id", "version", name="uq_profile_candidate_version"),
    )
    op.create_index(
        "ix_candidate_profile_versions_candidate_id", "candidate_profile_versions", ["candidate_id"]
    )
    candidates = sa.table(
        "candidates",
        sa.column("id", sa.String(36)),
        sa.column("profile_version", sa.Integer()),
        sa.column("source_fingerprint", sa.String(64)),
        sa.column("profile_snapshot", sa.JSON()),
        sa.column("created_at", sa.DateTime()),
    )
    versions = sa.table(
        "candidate_profile_versions",
        sa.column("id", sa.String(36)),
        sa.column("candidate_id", sa.String(36)),
        sa.column("version", sa.Integer()),
        sa.column("source_fingerprint", sa.String(64)),
        sa.column("profile_snapshot", sa.JSON()),
        sa.column("created_at", sa.DateTime()),
    )
    op.execute(
        sa.insert(versions).from_select(
            [
                "id",
                "candidate_id",
                "version",
                "source_fingerprint",
                "profile_snapshot",
                "created_at",
            ],
            sa.select(
                candidates.c.id
                + sa.literal("-v")
                + sa.cast(candidates.c.profile_version, sa.String()),
                candidates.c.id,
                candidates.c.profile_version,
                candidates.c.source_fingerprint,
                candidates.c.profile_snapshot,
                candidates.c.created_at,
            ),
        )
    )
    op.create_table(
        "resumes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(36),
            sa.ForeignKey("candidates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.String(255), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("candidate_id", "version", name="uq_resumes_candidate_version"),
        sa.UniqueConstraint("candidate_id", "source_sha256", name="uq_resumes_candidate_source"),
    )
    op.create_index("ix_resumes_candidate_id", "resumes", ["candidate_id"])


def downgrade():
    op.drop_table("resumes")
    op.drop_table("candidate_profile_versions")

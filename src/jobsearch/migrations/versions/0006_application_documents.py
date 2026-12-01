"""Version job-specific application documents and source hashes."""

import sqlalchemy as sa
from alembic import op

revision = "0006_application_documents"
down_revision = "0005_application_history"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "application_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(36),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.String(512), nullable=False),
        sa.Column("source_extension", sa.String(20), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("keywords", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "application_id", "kind", "version", name="uq_application_document_version"
        ),
    )
    op.create_index(
        "ix_application_documents_application_id", "application_documents", ["application_id"]
    )
    op.create_index(
        "ix_application_documents_application_created",
        "application_documents",
        ["application_id", "created_at"],
    )


def downgrade():
    op.drop_index(
        "ix_application_documents_application_created", table_name="application_documents"
    )
    op.drop_index("ix_application_documents_application_id", table_name="application_documents")
    op.drop_table("application_documents")

"""Persist interview prep artifacts and resumable mock interview turns."""

import sqlalchemy as sa
from alembic import op

revision = "0007_interview_preparation"
down_revision = "0006_application_documents"
branch_labels = None
depends_on = None


def upgrade():
    document_columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("application_documents")
    }
    if "context" not in document_columns:
        op.add_column("application_documents", sa.Column("context", sa.JSON(), nullable=True))
    op.execute(sa.text("UPDATE application_documents SET context = '{}' WHERE context IS NULL"))
    with op.batch_alter_table("application_documents") as batch:
        batch.alter_column("context", existing_type=sa.JSON(), nullable=False)
    op.create_table(
        "mock_interview_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(36),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("questions", sa.JSON(), nullable=False),
        sa.Column("current_index", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_mock_interview_sessions_application_id",
        "mock_interview_sessions",
        ["application_id"],
    )
    op.create_index("ix_mock_interview_sessions_status", "mock_interview_sessions", ["status"])
    op.create_index(
        "ix_mock_interview_sessions_application",
        "mock_interview_sessions",
        ["application_id"],
    )
    op.create_table(
        "mock_interview_turns",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("mock_interview_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("feedback", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("session_id", "sequence", name="uq_mock_turn_sequence"),
    )
    op.create_index("ix_mock_interview_turns_session_id", "mock_interview_turns", ["session_id"])
    op.create_index("ix_mock_interview_turns_session", "mock_interview_turns", ["session_id"])


def downgrade():
    op.drop_index("ix_mock_interview_turns_session", table_name="mock_interview_turns")
    op.drop_index("ix_mock_interview_turns_session_id", table_name="mock_interview_turns")
    op.drop_table("mock_interview_turns")
    op.drop_index("ix_mock_interview_sessions_application", table_name="mock_interview_sessions")
    op.drop_index("ix_mock_interview_sessions_status", table_name="mock_interview_sessions")
    op.drop_index("ix_mock_interview_sessions_application_id", table_name="mock_interview_sessions")
    op.drop_table("mock_interview_sessions")
    op.drop_column("application_documents", "context")

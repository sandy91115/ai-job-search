import sqlite3
import uuid
from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from jobsearch.core.database import (
    database_status,
    initialize_database,
    make_engine,
    session_factory,
)
from jobsearch.core.exceptions import DatabaseError
from jobsearch.models import Application, ApplicationStatus, Base, Candidate, Job


def test_status_does_not_create_database_or_directories(settings):
    assert database_status(settings).state == "missing"
    assert not settings.data_dir.exists()


def test_migration_is_repeatable_and_preserves_data(settings):
    assert initialize_database(settings).state == "current"
    engine = make_engine(settings)
    try:
        factory = session_factory(engine)
        with factory.begin() as session:
            candidate = Candidate(
                name="Test Candidate",
                source_fingerprint="a" * 64,
                profile_snapshot={"source": "fixture"},
            )
            job = Job(
                canonical_key="example_developer",
                company="Example",
                title="Developer",
                url="https://example.org/jobs/1",
            )
            session.add_all([candidate, job])
            session.flush()
            application = Application(candidate_id=candidate.id, job_id=job.id)
            session.add(application)
            session.flush()
            application_id = application.id
        initialize_database(settings)
        with factory() as session:
            saved = session.get(Application, application_id)
            assert saved.status == ApplicationStatus.DRAFTED
            assert saved.applied_at is None
            assert saved.created_at.tzinfo == UTC
            assert session.scalar(select(Candidate.name)) == "Test Candidate"
        with engine.connect() as connection:
            assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
    finally:
        engine.dispose()


def test_foreign_keys_and_transaction_rollback(settings):
    initialize_database(settings)
    engine = make_engine(settings)
    try:
        factory = session_factory(engine)
        with pytest.raises(IntegrityError), factory.begin() as session:
            session.add(
                Candidate(name="Rollback", source_fingerprint="b" * 64, profile_snapshot={})
            )
            session.flush()
            session.add(Application(candidate_id=str(uuid.uuid4()), job_id=str(uuid.uuid4())))
            session.flush()
        with factory() as session:
            assert session.scalar(select(Candidate)) is None
    finally:
        engine.dispose()


def test_duplicate_jobs_are_rejected(settings):
    initialize_database(settings)
    engine = make_engine(settings)
    try:
        with pytest.raises(IntegrityError), session_factory(engine).begin() as session:
            for _ in range(2):
                session.add(
                    Job(
                        canonical_key="same",
                        company="Example",
                        title="Developer",
                        url="https://example.org/jobs/1",
                    )
                )
            session.flush()
    finally:
        engine.dispose()


def test_database_rejects_unknown_status(settings):
    initialize_database(settings)
    engine = make_engine(settings)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO candidates VALUES ('c', 'Test', 1, :hash, '{}', :now)"),
                {"hash": "c" * 64, "now": datetime.now(UTC).isoformat()},
            )
            connection.execute(
                text(
                    "INSERT INTO jobs (id, canonical_key, company, title, url, description, "
                    "created_at) VALUES ('j', 'key', 'Example', 'Dev', :url, '', :now)"
                ),
                {"url": "https://example.org/jobs/2", "now": datetime.now(UTC).isoformat()},
            )
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO applications (id, candidate_id, job_id, status, created_at) "
                    "VALUES ('a', 'c', 'j', 'invented-status', :now)"
                ),
                {"now": datetime.now(UTC).isoformat()},
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize("kind", ["unmanaged", "incompatible", "inconsistent"])
def test_existing_incompatible_database_is_not_modified(settings, kind):
    settings.database_path.parent.mkdir(parents=True)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("CREATE TABLE important_data (value TEXT)")
        connection.execute("INSERT INTO important_data VALUES ('keep')")
        if kind != "unmanaged":
            connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
            revision = (
                "unknown"
                if kind == "incompatible"
                else "0002_resumes"
                if kind == "inconsistent"
                else "0001_foundation"
            )
            connection.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
    before = settings.database_path.read_bytes()
    assert database_status(settings).state == kind
    with pytest.raises(DatabaseError, match="no automatic"):
        initialize_database(settings)
    assert settings.database_path.read_bytes() == before

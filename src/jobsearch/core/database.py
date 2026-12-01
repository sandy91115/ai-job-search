"""SQLite/MySQL connection policy and Alembic-backed initialization."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import URL, Engine, create_engine, event, inspect, make_url, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from jobsearch.core.config import Settings
from jobsearch.core.exceptions import DatabaseError

TABLES_BY_MIGRATION = {
    "0001_foundation": {"candidates", "jobs", "applications"},
    "0002_resumes": {"candidate_profile_versions", "resumes"},
    "0003_job_discovery": {"job_source_runs"},
    "0004_job_evaluations": {"job_evaluations"},
    "0005_application_history": {"application_events"},
    "0006_application_documents": {"application_documents"},
    "0007_interview_preparation": {"mock_interview_sessions", "mock_interview_turns"},
    "0008_legacy_tracker": {"legacy_tracker_entries"},
    "0009_openai_usage": {"openai_usage"},
}


@dataclass(frozen=True)
class DatabaseStatus:
    state: str
    revision: str | None
    head: str


def migration_config() -> Config:
    config = Config()
    location = Path(__file__).resolve().parent.parent / "migrations"
    config.set_main_option("script_location", str(location).replace("%", "%%"))
    return config


def _revision_state(tables: set[str], revision: str, head: str, scripts: ScriptDirectory) -> str:
    history = list(scripts.walk_revisions())
    for index, migration in enumerate(history):
        if migration.revision == revision:
            required = set().union(
                *(TABLES_BY_MIGRATION.get(item.revision, set()) for item in history[index:])
            )
            if not required <= tables:
                return "inconsistent"
            return "current" if revision == head else "behind"
    return "incompatible"


def database_status(settings: Settings) -> DatabaseStatus:
    scripts = ScriptDirectory.from_config(migration_config())
    head = scripts.get_current_head()
    if head is None:
        raise DatabaseError("No database migrations were packaged with this installation.")
    url = _database_url(settings)
    if url.get_backend_name() == "sqlite":
        path = settings.database_path
        if not path.exists():
            return DatabaseStatus("missing", None, head)
    else:
        return _remote_database_status(url, head, scripts)
    try:
        # mode=ro avoids silently creating an empty DB, including during doctor/help checks.
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            if not tables:
                return DatabaseStatus("empty", None, head)
            if "alembic_version" not in tables:
                return DatabaseStatus("unmanaged", None, head)
            revisions = connection.execute("SELECT version_num FROM alembic_version").fetchall()
            if len(revisions) != 1:
                return DatabaseStatus("incompatible", None, head)
            revision = revisions[0][0]
            return DatabaseStatus(_revision_state(tables, revision, head, scripts), revision, head)
        finally:
            connection.close()
    except sqlite3.Error:
        raise DatabaseError(
            "Cannot inspect the SQLite database. Check its format and access."
        ) from None


def make_engine(settings: Settings) -> Engine:
    url = _database_url(settings)
    if url.get_backend_name() == "mysql":
        return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    engine = create_engine(url, connect_args={"timeout": 5})

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    return engine


def _database_url(settings: Settings) -> URL:
    if settings.database_url is None:
        return URL.create("sqlite+pysqlite", database=str(settings.database_path))
    try:
        url = make_url(settings.database_url.get_secret_value())
    except Exception:
        raise DatabaseError("Invalid database URL. Use a MySQL PyMySQL URL.") from None
    if url.drivername != "mysql+pymysql":
        raise DatabaseError("Unsupported database URL. Use mysql+pymysql for MySQL.")
    return url


def _remote_database_status(url: URL, head: str, scripts: ScriptDirectory) -> DatabaseStatus:
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            if not tables:
                return DatabaseStatus("empty", None, head)
            if "alembic_version" not in tables:
                return DatabaseStatus("unmanaged", None, head)
            revisions = connection.execute(text("SELECT version_num FROM alembic_version")).all()
            if len(revisions) != 1:
                return DatabaseStatus("incompatible", None, head)
            revision = revisions[0][0]
            return DatabaseStatus(_revision_state(tables, revision, head, scripts), revision, head)
    except SQLAlchemyError:
        raise DatabaseError(
            "Cannot connect to the configured MySQL database. Check the server, database, "
            "credentials, and access."
        ) from None
    finally:
        engine.dispose()


def session_factory(engine: Engine) -> sessionmaker[Session]:
    # Callers use factory.begin(): commit on success, rollback on failure, then close.
    return sessionmaker(bind=engine, expire_on_commit=False)


def prepare_database(settings: Settings) -> None:
    status = database_status(settings)
    if status.state in {"unmanaged", "incompatible", "inconsistent"}:
        raise DatabaseError(
            "Database is unmanaged, incompatible, or incomplete. Back it up and inspect it; "
            "no automatic stamp, reset, or overwrite was attempted."
        )
    if settings.database_url is None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.database_path.parent.mkdir(parents=True, exist_ok=True)


def initialize_database(settings: Settings) -> DatabaseStatus:
    try:
        prepare_database(settings)
        engine = make_engine(settings)
        try:
            with engine.begin() as connection:
                config = migration_config()
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        finally:
            engine.dispose()
        return database_status(settings)
    except (OSError, SQLAlchemyError, sqlite3.Error):
        raise DatabaseError(
            "Database initialization failed. Check directory access and database availability."
        ) from None

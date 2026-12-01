from alembic import context

from jobsearch.core.config import load_settings
from jobsearch.core.database import make_engine, prepare_database
from jobsearch.models import Base

config = context.config
target_metadata = Base.metadata


def migrate(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline SQL export is not supported yet. Use jobsearch db upgrade.")
elif config.attributes.get("connection") is not None:
    migrate(config.attributes["connection"])
else:
    settings = load_settings()
    prepare_database(settings)
    engine = make_engine(settings)
    try:
        with engine.begin() as connection:
            migrate(connection)
    finally:
        engine.dispose()

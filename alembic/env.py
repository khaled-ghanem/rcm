from alembic import context
from sqlalchemy import create_engine

from rcm.config import get_settings
from rcm.db import (
    dictation_models,  # noqa: F401  (registers the dictation tables)
    world_models,  # noqa: F401  (registers the knowledge-base and claims tables)
)
from rcm.db.models import Base

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()

from alembic import context
from sqlalchemy import create_engine, pool

from backend.app.core.config import DatabaseSettings
from backend.app.models import conversation  # register conversation tables
from backend.app.models.commerce import Base


if context.is_offline_mode():
    # SQL rendering never needs the configured host or credentials.
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(
        DatabaseSettings().url(migration=True), poolclass=pool.NullPool, hide_parameters=True
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()

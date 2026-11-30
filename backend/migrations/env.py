from alembic import context
from sqlalchemy.engine import Connection
from sqlmodel import SQLModel

from app.config import Settings
from app.db import make_engine


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=SQLModel.metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(dialect_name="sqlite", target_metadata=SQLModel.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif (configured := context.config.attributes.get("connection")) is not None:
    migrate(configured)
else:
    engine = make_engine(Settings())
    with engine.begin() as connection:
        migrate(connection)

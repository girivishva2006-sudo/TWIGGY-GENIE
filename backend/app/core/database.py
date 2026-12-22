from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings

settings = Settings()
engine = create_engine(
    settings.url(), pool_pre_ping=True, pool_recycle=300, pool_size=5,
    max_overflow=5, pool_timeout=15, hide_parameters=True,
    connect_args={"connect_timeout": 10, "prepare_threshold": None},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session

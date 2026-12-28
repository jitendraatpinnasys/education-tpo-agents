"""Database engine and session. One place for both."""

from collections.abc import Iterator

from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

# JSONB on PostgreSQL, plain JSON elsewhere (tests run on SQLite).
Json = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


_engine = None
_factory = None


def init(url: str | None = None):
    global _engine, _factory
    url = url or settings().database_url
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    _engine = create_engine(url, **kw)
    _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session() -> Session:
    if _factory is None:
        init()
    return _factory()


def get_db() -> Iterator[Session]:
    db = session()
    try:
        yield db
    finally:
        db.close()

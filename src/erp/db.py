from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from erp.config import get_sqlalchemy_url


@lru_cache(maxsize=None)
def make_engine(database_url: str | None = None):
    return create_engine(get_sqlalchemy_url(database_url), pool_pre_ping=True)


@lru_cache(maxsize=None)
def make_session_factory(database_url: str | None = None):
    return sessionmaker(bind=make_engine(database_url), expire_on_commit=False)

@lru_cache
def get_session_factory():
    """One engine/pool for the whole API process, created on first use."""
    return make_session_factory()


def get_db():
    with get_session_factory()() as session:
        yield session

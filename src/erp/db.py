from threading import RLock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from erp.config import get_sqlalchemy_url


_engine_lock = RLock()
_engines = {}
_session_factories = {}


def make_engine(database_url: str | None = None):
    cache_key = database_url
    with _engine_lock:
        engine = _engines.get(cache_key)
        if engine is None:
            url = get_sqlalchemy_url(database_url)
            engine = create_engine(url, pool_pre_ping=True)
            _engines[cache_key] = engine
        return engine


def make_session_factory(database_url: str | None = None):
    cache_key = database_url
    with _engine_lock:
        factory = _session_factories.get(cache_key)
        if factory is None:
            engine = _engines.get(cache_key)
            if engine is None:
                url = get_sqlalchemy_url(database_url)
                engine = create_engine(url, pool_pre_ping=True)
                _engines[cache_key] = engine
            factory = sessionmaker(bind=engine, expire_on_commit=False)
            _session_factories[cache_key] = factory
        return factory


def get_session_factory():
    """One engine/pool for the whole API process, created on first use."""
    return make_session_factory()


def get_db():
    with get_session_factory()() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


get_global_db = get_db


def dispose_global_engine() -> None:
    """Dispose the shared control-plane pool during application shutdown."""
    with _engine_lock:
        engines = list(_engines.values())
        _engines.clear()
        _session_factories.clear()
    for engine in engines:
        engine.dispose()

"""Tenant database routing backed by the shared business registry."""
from __future__ import annotations

import os
import re
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from threading import RLock
from typing import Callable

from fastapi import Depends, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from erp.config import get_sqlalchemy_url, load_config
from erp.db import get_db
from erp.models import Business, UserSession
from erp.routes.auth.routes import current_session

_DATABASE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class TenantDatabaseConfigurationError(ValueError):
    """The central registry contains an invalid or conflicting DB assignment."""


TENANT_DATABASE_PREFIX = "trueqty_"


def tenant_database_name(company_name: str, company_id: int, taken: set[str] | frozenset[str] = frozenset()) -> str:
    """Return ``trueqty_<company>`` for a company, e.g. ``trueqty_acme_traders``.

    The company name is lowercased and reduced to ``[a-z0-9_]``. If the result is
    empty or already ``taken`` by another tenant, ``_<company_id>`` is appended.
    The name is truncated to PostgreSQL's 63-character limit.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", company_name.lower()).strip("_")
    candidates = [f"{TENANT_DATABASE_PREFIX}{slug}"[:63]] if slug else []
    suffix = f"_{company_id}"
    candidates.append(f"{TENANT_DATABASE_PREFIX}{slug}"[: 63 - len(suffix)] + suffix)
    for name in candidates:
        if name not in taken and _DATABASE_NAME.fullmatch(name):
            return name
    raise TenantDatabaseConfigurationError(f"Cannot derive a tenant database name for company {company_id}")


def tenant_database_url(base_url: str, database_name: str) -> str:
    if not isinstance(database_name, str) or not _DATABASE_NAME.fullmatch(database_name):
        raise TenantDatabaseConfigurationError("invalid tenant database name")
    parsed = make_url(base_url)
    if not parsed.drivername.startswith("postgresql"):
        raise TenantDatabaseConfigurationError("tenant routing requires PostgreSQL")
    if parsed.database == database_name:
        raise TenantDatabaseConfigurationError("tenant database cannot be the control-plane database")
    return parsed.set(database=database_name).render_as_string(hide_password=False)


@dataclass(frozen=True)
class TenantEngine:
    tenant_id: int
    database_name: str
    engine: Engine
    session_factory: sessionmaker


class TenantEngineRegistry:
    """Thread-safe bounded LRU cache of tenant engines and session factories."""

    def __init__(
        self,
        base_url: str,
        *,
        max_engines: int,
        pool_size: int,
        max_overflow: int,
        pool_timeout: int,
        engine_factory: Callable[..., Engine] = create_engine,
    ) -> None:
        if max_engines < 1 or pool_size < 1 or max_overflow < 0 or pool_timeout < 1:
            raise ValueError("tenant engine and pool limits are invalid")
        self._base_url = base_url
        self._max_engines = max_engines
        self._pool_size = pool_size
        self._max_overflow = max_overflow
        self._pool_timeout = pool_timeout
        self._engine_factory = engine_factory
        self._entries: OrderedDict[int, TenantEngine] = OrderedDict()
        self._tenant_databases: dict[int, str] = {}
        self._database_owners: dict[str, int] = {}
        self._lock = RLock()

    def get(self, tenant_id: int, database_name: str) -> TenantEngine:
        if tenant_id <= 0 or not isinstance(database_name, str) or not _DATABASE_NAME.fullmatch(database_name):
            raise TenantDatabaseConfigurationError("invalid tenant database assignment")
        with self._lock:
            owner = self._database_owners.get(database_name)
            if owner is not None and owner != tenant_id:
                raise TenantDatabaseConfigurationError(
                    "database is already assigned to another tenant"
                )

            previous_database = self._tenant_databases.get(tenant_id)
            if previous_database is not None and previous_database != database_name:
                old_entry = self._entries.pop(tenant_id, None)
                if old_entry is not None:
                    old_entry.engine.dispose()
                if self._database_owners.get(previous_database) == tenant_id:
                    del self._database_owners[previous_database]

            entry = self._entries.get(tenant_id)
            if entry is not None:
                if entry.database_name != database_name:
                    entry.engine.dispose()
                    del self._entries[tenant_id]
                else:
                    self._entries.move_to_end(tenant_id)
                    return entry

            url = tenant_database_url(self._base_url, database_name)
            engine = self._engine_factory(
                url,
                pool_pre_ping=True,
                pool_size=self._pool_size,
                max_overflow=self._max_overflow,
                pool_timeout=self._pool_timeout,
            )
            entry = TenantEngine(
                tenant_id=tenant_id,
                database_name=database_name,
                engine=engine,
                session_factory=sessionmaker(bind=engine, expire_on_commit=False),
            )
            self._tenant_databases[tenant_id] = database_name
            self._database_owners[database_name] = tenant_id
            self._entries[tenant_id] = entry
            while len(self._entries) > self._max_engines:
                evicted_id, evicted = self._entries.popitem(last=False)
                evicted.engine.dispose()
                # Keep the assignment to prevent another tenant from reusing its DB.
                if self._tenant_databases.get(evicted_id) != evicted.database_name:
                    self._tenant_databases.pop(evicted_id, None)
            return entry

    def dispose_tenant(self, tenant_id: int) -> None:
        with self._lock:
            entry = self._entries.pop(tenant_id, None)
            if entry is not None:
                entry.engine.dispose()
            database_name = self._tenant_databases.pop(tenant_id, None)
            if database_name is not None and self._database_owners.get(database_name) == tenant_id:
                self._database_owners.pop(database_name, None)

    def dispose_all(self) -> None:
        with self._lock:
            entries = list(self._entries.values())
            self._entries.clear()
            self._tenant_databases.clear()
            self._database_owners.clear()
        for entry in entries:
            entry.engine.dispose()

    @property
    def cached_tenant_ids(self) -> tuple[int, ...]:
        with self._lock:
            return tuple(self._entries)


def _env_limit(name: str, *, allow_zero: bool = False) -> int:
    load_config()
    try:
        value = int(os.environ[name])
    except (KeyError, ValueError) as exc:
        raise RuntimeError(f"Set {name} to an integer in .env") from exc
    if (value < 0 if allow_zero else value < 1):
        qualifier = "non-negative" if allow_zero else "positive"
        raise RuntimeError(f"{name} must be {qualifier}")
    return value


@lru_cache(maxsize=1)
def get_tenant_engine_registry() -> TenantEngineRegistry:
    return TenantEngineRegistry(
        get_sqlalchemy_url(),
        max_engines=_env_limit("TENANT_ENGINE_CACHE_SIZE"),
        pool_size=_env_limit("TENANT_DB_POOL_SIZE"),
        max_overflow=_env_limit("TENANT_DB_MAX_OVERFLOW", allow_zero=True),
        pool_timeout=_env_limit("TENANT_DB_POOL_TIMEOUT"),
    )


def dispose_tenant_engines() -> None:
    if get_tenant_engine_registry.cache_info().currsize:
        get_tenant_engine_registry().dispose_all()
    get_tenant_engine_registry.cache_clear()


def resolve_authenticated_business(
    central_db: Session, user_session: UserSession
) -> Business:
    """Resolve only from the authenticated central user; accepts no client tenant ID."""
    business_id = user_session.user.business_id
    if business_id is None:
        raise HTTPException(status_code=403, detail="No business is assigned to this account")
    business = central_db.scalar(
        select(Business).where(
            Business.id == business_id,
            Business.company_id == user_session.user.company_id,
        )
    )
    if business is None or not business.database_name:
        raise HTTPException(status_code=403, detail="Business tenant is unavailable")
    return business


def get_current_business(
    central_db: Session = Depends(get_db),
    user_session: UserSession = Depends(current_session),
) -> Business:
    return resolve_authenticated_business(central_db, user_session)


def get_tenant_db(business: Business = Depends(get_current_business)):
    registry = get_tenant_engine_registry()
    try:
        entry = registry.get(business.id, business.database_name)
    except TenantDatabaseConfigurationError as exc:
        raise HTTPException(status_code=503, detail="Tenant database configuration is invalid") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Tenant database is unavailable") from exc

    session = entry.session_factory()
    try:
        # Force connection acquisition here so unavailable DBs return a clean 503.
        session.connection()
        yield session
        session.commit()
    except (OperationalError, InterfaceError) as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail="Tenant database is unavailable") from exc
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

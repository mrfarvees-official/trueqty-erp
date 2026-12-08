from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from erp.models import Base, Business, Company, IsolatedBase
from erp.models.enums import CompanyStatus
from erp.models.isolated.feature import Feature
from erp.migrate.render import render_initial_migration
from erp.tenant_db import (
    TenantDatabaseConfigurationError,
    TenantEngineRegistry,
    resolve_authenticated_business,
    tenant_database_url,
)


BASE_URL = "postgresql+psycopg://tenant_user:tenant_password@localhost/central"


def sqlite_engine_factory(directory: Path):
    def create(url, **kwargs):
        database = make_url(url).database
        return create_engine(
            f"sqlite:///{directory / (database + '.sqlite')}?timeout=10",
            connect_args={"check_same_thread": False},
            **kwargs,
        )

    return create


def registry_for(directory: Path, *, max_engines=4):
    return TenantEngineRegistry(
        BASE_URL,
        max_engines=max_engines,
        pool_size=3,
        max_overflow=2,
        pool_timeout=5,
        engine_factory=sqlite_engine_factory(directory),
    )


def create_tenant_schema(registry, tenant_id, database_name):
    entry = registry.get(tenant_id, database_name)
    IsolatedBase.metadata.create_all(entry.engine)
    return entry


def test_tenant_url_uses_database_name_and_rejects_unsafe_names():
    url = tenant_database_url(BASE_URL, "tenant_42")
    parsed = make_url(url)

    assert parsed.database == "tenant_42"
    assert parsed.username == "tenant_user"
    assert parsed.password == "tenant_password"
    with pytest.raises(TenantDatabaseConfigurationError):
        tenant_database_url(BASE_URL, "tenant_42;drop database central")
    with pytest.raises(TenantDatabaseConfigurationError):
        tenant_database_url("sqlite:///central.db", "tenant_42")
    with pytest.raises(TenantDatabaseConfigurationError):
        tenant_database_url(BASE_URL, "central")


def test_tenant_database_backfill_creates_only_when_missing(monkeypatch):
    from erp.migrate import tenants

    class Connection:
        def __init__(self, database_exists):
            self.database_exists = database_exists
            self.sql = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execution_options(self, **_kwargs):
            return self

        def scalar(self, *_args, **_kwargs):
            return 1 if self.database_exists else None

        def exec_driver_sql(self, statement):
            self.sql.append(statement)

    class Engine:
        class Dialect:
            class Preparer:
                @staticmethod
                def quote(name):
                    return f'"{name}"'

            identifier_preparer = Preparer()

        dialect = Dialect()

        def __init__(self, exists):
            self.connection = Connection(exists)
            self.calls = 0

        def connect(self):
            self.calls += 1
            return self.connection

        def dispose(self):
            pass

    engine = Engine(exists=False)
    monkeypatch.setattr(tenants, "create_engine", lambda *_args, **_kwargs: engine)
    assert tenants.ensure_tenant_database(BASE_URL, "tenant_8") is True
    assert engine.connection.sql == ['CREATE DATABASE "tenant_8"']

    existing = Engine(exists=True)
    monkeypatch.setattr(tenants, "create_engine", lambda *_args, **_kwargs: existing)
    assert tenants.ensure_tenant_database(BASE_URL, "tenant_8") is False
    assert existing.connection.sql == []


def test_tenant_resolution_uses_only_authenticated_user_business_context():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as central_db:
        company = Company(id=1, name="Tenant A", status=CompanyStatus.live)
        central_db.add(company)
        central_db.flush()
        business = Business(
            id=10,
            company_id=company.id,
            name="Tenant A",
            database_name="tenant_a",
        )
        central_db.add(business)
        central_db.commit()

        authenticated = SimpleNamespace(
            user=SimpleNamespace(business_id=business.id, company_id=company.id)
        )
        assert resolve_authenticated_business(central_db, authenticated).id == business.id

        unassigned = SimpleNamespace(
            user=SimpleNamespace(business_id=None, company_id=company.id)
        )
        with pytest.raises(HTTPException) as error:
            resolve_authenticated_business(central_db, unassigned)
        assert error.value.status_code == 403

        wrong_company = SimpleNamespace(
            user=SimpleNamespace(business_id=business.id, company_id=999)
        )
        with pytest.raises(HTTPException) as error:
            resolve_authenticated_business(central_db, wrong_company)
        assert error.value.status_code == 403
    engine.dispose()


def test_initial_tenant_migration_uses_only_isolated_metadata():
    sql = render_initial_migration(IsolatedBase.metadata)

    assert "CREATE TABLE features" in sql
    assert "CREATE TABLE users" not in sql
    assert "CREATE TABLE businesses" not in sql
    assert "REFERENCES users" not in sql
    assert "REFERENCES companies" not in sql


def test_tenant_engines_are_cached_bounded_and_disposed(tmp_path):
    registry = registry_for(tmp_path, max_engines=2)
    first = registry.get(1, "tenant_a")
    second = registry.get(2, "tenant_b")
    second_pool = second.engine.pool

    assert registry.get(1, "tenant_a") is first
    assert registry.cached_tenant_ids == (2, 1)
    registry.get(3, "tenant_c")

    assert registry.cached_tenant_ids == (1, 3)
    assert second.engine.pool is not second_pool
    registry.dispose_tenant(1)
    assert registry.cached_tenant_ids == (3,)
    registry.dispose_all()
    assert registry.cached_tenant_ids == ()


def test_a_database_cannot_be_assigned_to_two_tenants(tmp_path):
    registry = registry_for(tmp_path)
    registry.get(1, "tenant_shared")

    with pytest.raises(TenantDatabaseConfigurationError):
        registry.get(2, "tenant_shared")


def test_tenant_a_and_b_data_are_isolated(tmp_path):
    registry = registry_for(tmp_path)
    tenant_a = create_tenant_schema(registry, 1, "tenant_a")
    tenant_b = create_tenant_schema(registry, 2, "tenant_b")

    for entry, name in ((tenant_a, "A only"), (tenant_b, "B only")):
        with entry.session_factory() as session:
            session.add(Feature(id=1, name=name, sub_feature=False))
            session.commit()

    with tenant_a.session_factory() as session:
        assert session.scalar(select(Feature.name)) == "A only"
    with tenant_b.session_factory() as session:
        assert session.scalar(select(Feature.name)) == "B only"
    registry.dispose_all()


def test_concurrent_tenant_requests_keep_database_context_separate(tmp_path):
    registry = registry_for(tmp_path)
    entries = {
        1: create_tenant_schema(registry, 1, "tenant_a"),
        2: create_tenant_schema(registry, 2, "tenant_b"),
    }
    for tenant_id, entry in entries.items():
        with entry.session_factory() as session:
            session.add(Feature(id=tenant_id, name=f"tenant-{tenant_id}", sub_feature=False))
            session.commit()

    def read_for(tenant_id):
        entry = registry.get(tenant_id, f"tenant_{'a' if tenant_id == 1 else 'b'}")
        with entry.session_factory() as session:
            return session.scalar(select(Feature.name))

    requests = [1, 2] * 20
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(read_for, requests))

    assert results == ["tenant-1" if tenant_id == 1 else "tenant-2" for tenant_id in requests]
    registry.dispose_all()


def test_tenant_dependency_commits_success_and_rolls_back_exceptions(tmp_path, monkeypatch):
    from erp import tenant_db

    registry = registry_for(tmp_path)
    monkeypatch.setattr(tenant_db, "get_tenant_engine_registry", lambda: registry)
    business = SimpleNamespace(id=1, database_name="tenant_a")
    entry = create_tenant_schema(registry, 1, "tenant_a")

    successful = tenant_db.get_tenant_db(business=business)
    session = next(successful)
    session.add(Feature(id=1, name="committed", sub_feature=False))
    with pytest.raises(StopIteration):
        next(successful)
    assert not session.in_transaction()

    failed = tenant_db.get_tenant_db(business=business)
    session = next(failed)
    session.add(Feature(id=2, name="rolled back", sub_feature=False))
    with pytest.raises(RuntimeError, match="route failed"):
        failed.throw(RuntimeError("route failed"))

    with entry.session_factory() as verify:
        names = verify.scalars(select(Feature.name).order_by(Feature.id)).all()
    assert names == ["committed"]
    registry.dispose_all()


def test_unavailable_tenant_database_returns_service_unavailable(tmp_path, monkeypatch):
    from erp import tenant_db

    missing_parent = tmp_path / "does-not-exist"
    registry = TenantEngineRegistry(
        BASE_URL,
        max_engines=2,
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
        engine_factory=sqlite_engine_factory(missing_parent),
    )
    monkeypatch.setattr(tenant_db, "get_tenant_engine_registry", lambda: registry)
    business = SimpleNamespace(id=3, database_name="tenant_missing")
    dependency = tenant_db.get_tenant_db(business=business)

    with pytest.raises(HTTPException) as error:
        next(dependency)
    assert error.value.status_code == 503
    assert "unavailable" in error.value.detail
    registry.dispose_all()


def test_tenant_migration_failures_are_reported_and_other_tenants_continue(monkeypatch):
    from erp.migrate import tenants as tenant_migrations

    applied = []
    monkeypatch.setattr(
        tenant_migrations,
        "registered_tenants",
        lambda: [(1, "A", "tenant_a"), (2, "B", "tenant_b")],
    )

    def fake_run(url, _directory, *, dry_run=False):
        database = make_url(url).database
        applied.append(database)
        if database == "tenant_a":
            raise tenant_migrations.MigrationFailure("0001_initial.sql")

    monkeypatch.setattr(tenant_migrations, "run_migrations", fake_run)
    with pytest.raises(tenant_migrations.TenantMigrationFailures) as error:
        tenant_migrations.run_tenant_migrations(BASE_URL, Path("migrations/tenants"))

    assert applied == ["tenant_a", "tenant_b"]
    assert "tenant 1 (A)" in str(error.value)
    assert "0001_initial.sql" in str(error.value)


def test_tenant_database_name_is_trueqty_prefixed_slug_with_collision_fallback():
    from erp.tenant_db import tenant_database_name

    assert tenant_database_name("Acme Traders Ltd.", 7) == "trueqty_acme_traders_ltd"
    assert tenant_database_name("TrueQty", 1) == "trueqty_trueqty"
    assert tenant_database_name("Acme", 7, {"trueqty_acme"}) == "trueqty_acme_7"
    assert tenant_database_name("!!!", 9) == "trueqty__9"
    assert len(tenant_database_name("x" * 100, 12345)) <= 63

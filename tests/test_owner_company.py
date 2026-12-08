import pytest
from sqlalchemy.exc import IntegrityError

from erp import auth
from erp.backfill import ensure_owner_company
from erp.models import Company
from erp.models.tenancy.company import CompanyStatus

from test_auth_service import add_user, db  # noqa: F401


def test_owner_admin_requires_admin_role_and_owner_company(db):
    user = add_user(db, role_name="admin")
    assert not auth.is_owner_admin(user)
    db.get(Company, 1).is_owner = True
    db.commit()
    assert auth.is_owner_admin(user)


def test_owner_flag_does_not_grant_non_admins(db):
    db.get(Company, 1).is_owner = True
    user = add_user(db)
    assert not auth.is_owner_admin(user)


def test_only_one_owner_company(db):
    db.get(Company, 1).is_owner = True
    db.commit()
    db.add(Company(id=2, name="Client", status=CompanyStatus.live, is_owner=True))
    with pytest.raises(IntegrityError):
        db.commit()


def _seed_env(monkeypatch):
    for k, v in {
        "ERP_SEED_COMPANY_NAME": "Test", "ERP_SEED_BRANCH_NAME": "Main",
        "ERP_SEED_BRANCH_ADDRESS": "Addr", "ERP_SEED_TENANT_DATABASE_NAME": "tenant_test",
        "ERP_SEED_ADMIN_EMAIL": "boss@example.com", "ERP_SEED_ADMIN_USERNAME": "boss",
        "ERP_SEED_ADMIN_PASSWORD": "s3cret-pass", "DATABASE_URL": "postgresql://u:p@localhost/erp",
    }.items():
        monkeypatch.setenv(k, v)


def test_backfill_seeds_owner_company_then_ignores_it(db, monkeypatch):
    _seed_env(monkeypatch)
    result = ensure_owner_company(db)
    db.commit()
    assert result["created_admin"] is True
    company = db.get(Company, 1)  # existing same-name company is adopted, not duplicated
    assert company.is_owner
    assert ensure_owner_company(db) is None


def test_existing_owner_is_left_untouched(db, monkeypatch):
    _seed_env(monkeypatch)
    db.add(Company(id=2, name="Parent", status=CompanyStatus.stopped, is_owner=True))
    db.commit()
    assert ensure_owner_company(db) is None
    assert db.get(Company, 2).status is CompanyStatus.stopped
    assert not db.get(Company, 1).is_owner


def test_parent_and_tenant_migrations_are_routed_separately(monkeypatch, tmp_path):
    from erp.migrate import tenants

    calls = []
    monkeypatch.setattr(tenants, "registered_tenants", lambda: [(1, "TrueQty", "trueqty_trueqty"), (2, "Acme", "trueqty_acme")])
    monkeypatch.setattr(tenants, "owner_business_ids", lambda: {1})
    monkeypatch.setattr(tenants, "run_migrations", lambda url, directory, dry_run=False: calls.append((url, directory)))
    tenant_dir = tmp_path / "tenants"
    tenants.run_tenant_migrations("postgresql://u:p@localhost/erp", tenant_dir)
    by_db = {url.rsplit("/", 1)[1]: directory for url, directory in calls}
    assert by_db == {"trueqty_trueqty": tmp_path / "parent", "trueqty_acme": tenant_dir}


def test_parent_metadata_is_separate_from_tenant_metadata():
    from erp.models import IsolatedBase, ParentBase

    assert ParentBase.metadata is not IsolatedBase.metadata
    assert not set(ParentBase.metadata.tables) & set(IsolatedBase.metadata.tables)


def test_feature_catalog_sync_is_idempotent_and_preserves_user_values(monkeypatch):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from erp.backfill import ensure_feature_catalog
    from erp.models import IsolatedBase
    from erp.models.catalog import definitions as defs
    from erp.models.isolated import Feature, FeaturesCost, Package, PackageFeatures

    monkeypatch.setattr(defs, "FEATURES", (
        defs.FeatureDef("Sales", default_price=100),
        defs.FeatureDef("Invoices", parent="Sales"),
    ))
    monkeypatch.setattr(defs, "PACKAGES", (defs.PackageDef("Starter", ("Sales", "Invoices"), discount=0.1),))
    engine = create_engine("sqlite:///:memory:")
    IsolatedBase.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        first = ensure_feature_catalog(db)
        assert first == {"features": 2, "packages": 1, "package_features": 2, "prices": 1}
        db.commit()
        # user-managed edits survive a re-run
        db.scalar(select(Package)).discount = 0.5
        db.scalar(select(FeaturesCost)).price = 999
        db.commit()
        assert ensure_feature_catalog(db) == {"features": 0, "packages": 0, "package_features": 0, "prices": 0}
        assert db.scalar(select(Package)).discount == 0.5
        assert db.scalar(select(FeaturesCost)).price == 999
        assert db.scalar(select(Feature).where(Feature.name == "Invoices")).sub_feature is True
        # a new catalog entry is picked up; soft-deleted rows are not revived
        sales = db.scalar(select(Feature).where(Feature.name == "Sales"))
        sales.soft_delete()
        monkeypatch.setattr(defs, "FEATURES", defs.FEATURES + (defs.FeatureDef("Reports"),))
        db.commit()
        assert ensure_feature_catalog(db)["features"] == 1
        assert db.scalar(select(Feature).where(Feature.name == "Sales").execution_options(include_deleted=True)).deleted_at is not None
    engine.dispose()


def test_feature_catalog_skipped_without_catalog_tables():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from erp.backfill import ensure_feature_catalog

    engine = create_engine("sqlite:///:memory:")
    with sessionmaker(engine)() as db:
        assert ensure_feature_catalog(db) == {"features": 0, "packages": 0, "package_features": 0, "prices": 0}
    engine.dispose()

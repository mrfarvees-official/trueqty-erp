from datetime import timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy import BigInteger

from erp import auth
from erp.models import AccountStatus, Base, Branch, Company, Role, User, UserSession
from erp.models.tanancy.branch import BranchStatus
from erp.models.tanancy.company import CompanyStatus


@compiles(BigInteger, "sqlite")
def _sqlite_bigint_as_integer(_type, _compiler, **_kw):
    # SQLite only autoincrements a PK declared exactly INTEGER.
    return "INTEGER"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    @event.listens_for(Session, "loaded_as_persistent")
    def ensure_aware(_session, instance):
        if isinstance(instance, UserSession):
            for name in ("expires_at", "last_seen_at", "revoked_at", "reauth_at"):
                value = getattr(instance, name)
                if value is not None and value.tzinfo is None:
                    setattr(instance, name, value.replace(tzinfo=timezone.utc))

    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        company = Company(id=1, name="Test", status=CompanyStatus.live)
        branch = Branch(id=1, company_id=1, name="Main", address="Test address", status=BranchStatus.live)
        session.add_all([company, branch])
        session.commit()
        yield session
    event.remove(Session, "loaded_as_persistent", ensure_aware)
    engine.dispose()


def add_user(db, *, email="person@example.com", password="correct horse",
             status=AccountStatus.active, deleted=False, username="person", role_name=None):
    role = None
    if role_name:
        role = Role(id=1, company_id=1, name=role_name, description=role_name)
        db.add(role)
        db.flush()
    user = User(id=1 if db.get(User, 1) is None else 2, company_id=1, branch_id=1,
                role_id=role.id if role else None, email=email, username=username,
                password=auth.ph.hash(password), status=status)
    if deleted:
        user.deleted_at = auth.now()
    db.add(user)
    db.commit()
    return user


def test_login_success_stores_only_token_hash_and_normalizes_email(db):
    add_user(db)
    user, token = auth.login(db, " PERSON@example.com ", "correct horse", True)
    session = db.query(UserSession).one()
    assert user.email == "person@example.com"
    assert session.token_hash == auth.hash_token(token)
    assert token not in session.token_hash
    assert session.remember is True
    assert session.expires_at > auth.now() + timedelta(days=29)


@pytest.mark.parametrize("email,password,status,deleted", [
    ("person@example.com", "wrong", AccountStatus.active, False),
    ("missing@example.com", "wrong", AccountStatus.active, False),
    ("person@example.com", "correct horse", AccountStatus.suspended, False),
    ("person@example.com", "correct horse", AccountStatus.active, True),
])
def test_login_rejects_invalid_or_unavailable_accounts(db, email, password, status, deleted):
    add_user(db, status=status, deleted=deleted)
    with pytest.raises(auth.AuthError, match="Invalid email or password"):
        auth.login(db, email, password, False)


def test_dummy_hash_edge_does_not_authenticate_unknown_user(db, monkeypatch):
    monkeypatch.setattr(auth, "DUMMY_HASH", auth.ph.hash("dummy password"))
    with pytest.raises(auth.AuthError, match="Invalid email or password"):
        auth.login(db, "unknown@example.com", "dummy password", False)


def test_resume_logout_idle_and_remember_expiry(db):
    add_user(db)
    with pytest.raises(auth.AuthError, match="Session expired"):
        auth.resume(db, "garbage-token")
    user, token = auth.login(db, "person@example.com", "correct horse", False)
    assert auth.resume(db, token).id == user.id
    session = db.query(UserSession).one()
    session.last_seen_at = auth.now() - timedelta(hours=3)
    db.commit()
    with pytest.raises(auth.AuthError, match="Session timed out"):
        auth.resume(db, token)
    auth.logout(db, token)
    with pytest.raises(auth.AuthError, match="Session expired"):
        auth.resume(db, token)


def test_remember_survives_idle_but_not_absolute_expiry(db):
    add_user(db)
    _, token = auth.login(db, "person@example.com", "correct horse", True)
    session = db.query(UserSession).one()
    session.last_seen_at = auth.now() - timedelta(days=3)
    db.commit()
    assert auth.resume(db, token).email == "person@example.com"
    session = db.query(UserSession).one()
    session.expires_at = auth.now() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(auth.AuthError, match="Session expired"):
        auth.resume(db, token)


def test_admin_is_not_remembered_and_has_admin_idle_limit(db):
    add_user(db, username="admin", role_name="admin")
    _, token = auth.login(db, "person@example.com", "correct horse", True)
    session = db.query(UserSession).one()
    assert not session.remember
    session.last_seen_at = auth.now() - timedelta(minutes=31)
    db.commit()
    with pytest.raises(auth.AuthError, match="Session timed out"):
        auth.resume(db, token)


@pytest.mark.parametrize("status,deleted", [(AccountStatus.suspended, False), (AccountStatus.active, True)])
def test_account_changes_revoke_access_immediately(db, status, deleted):
    user = add_user(db)
    _, token = auth.login(db, user.email, "correct horse", False)
    user.status = status
    if deleted:
        user.deleted_at = auth.now()
    db.commit()
    with pytest.raises(auth.AuthError, match="Account unavailable"):
        auth.resume(db, token)


def test_logout_all_and_reauth(db):
    user = add_user(db, role_name="admin")
    _, first = auth.login(db, user.email, "correct horse", False)
    _, second = auth.login(db, user.email, "correct horse", False)
    assert not auth.is_fresh(auth.get_session(db, first))
    with pytest.raises(auth.AuthError):
        auth.reauth(db, first, "wrong")
    session = auth.reauth(db, first, "correct horse")
    assert auth.is_fresh(session)
    auth.logout_all(db, user.id)
    with pytest.raises(auth.AuthError, match="Session expired"):
        auth.resume(db, second)

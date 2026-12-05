"""Authentication rules shared by the desktop client and HTTP routes."""
import secrets
from datetime import datetime, timedelta, timezone
import hashlib

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from erp.models import AccountStatus, User, UserSession
from erp.models.tanancy.setting import DEFAULT_SETTINGS, get_setting

ph = PasswordHasher()
DUMMY_HASH = ph.hash("not-a-real-password")
REMEMBER_TTL = timedelta(days=DEFAULT_SETTINGS["auth.remember_ttl_days"])
NORMAL_TTL = timedelta(hours=DEFAULT_SETTINGS["auth.session_ttl_hours"])
IDLE_USER = timedelta(hours=DEFAULT_SETTINGS["auth.user_idle_timeout_hours"])
IDLE_ADMIN = timedelta(minutes=DEFAULT_SETTINGS["auth.admin_idle_timeout_minutes"])
REAUTH_WINDOW = timedelta(minutes=DEFAULT_SETTINGS["auth.reauth_window_minutes"])


class AuthError(Exception):
    """Credential or session error safe to show to a user."""


def now() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_admin(user: User) -> bool:
    role = getattr(user, "role", None)
    return role is not None and role.deleted_at is None and role.name == "admin"


def create_session(db: Session, user: User, remember: bool,
                   ip: str | None = None, user_agent: str | None = None
                   ) -> tuple[UserSession, str]:
    remember = bool(remember and not is_admin(user))
    created = now()
    ttl = timedelta(days=int(get_setting(db, "auth.remember_ttl_days", 30))) if remember else timedelta(
        hours=int(get_setting(db, "auth.session_ttl_hours", 12))
    )
    token = secrets.token_urlsafe(32)
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        remember=remember,
        expires_at=created + ttl,
        last_seen_at=created,
        ip=ip,
        user_agent=user_agent,
    )
    db.add(session)
    db.commit()
    return session, token


def login(db: Session, email: str, password: str, remember: bool,
          ip: str | None = None, user_agent: str | None = None) -> tuple[User, str]:
    email = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    encoded = user.password if user is not None else DUMMY_HASH
    try:
        matches = ph.verify(encoded, password)
    except (VerifyMismatchError, InvalidHashError):
        matches = False
    if (not matches or user is None or user.deleted_at is not None
            or user.status != AccountStatus.active):
        raise AuthError("Invalid email or password")
    if ph.check_needs_rehash(user.password):
        user.password = ph.hash(password)
    _session, token = create_session(db, user, remember, ip, user_agent)
    return user, token


def get_session(db: Session, token: str) -> UserSession:
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if session is None or session.revoked_at is not None or session.expires_at <= now():
        raise AuthError("Session expired")
    return session


def resume(db: Session, token: str) -> User:
    session = get_session(db, token)
    user = session.user
    if user is None or user.deleted_at is not None or user.status != AccountStatus.active:
        raise AuthError("Account unavailable")
    idle_limit = (
        timedelta(minutes=int(get_setting(db, "auth.admin_idle_timeout_minutes", 30)))
        if is_admin(user)
        else timedelta(hours=int(get_setting(db, "auth.user_idle_timeout_hours", 2)))
    )
    if (is_admin(user) or not session.remember) and now() - session.last_seen_at > idle_limit:
        session.revoked_at = now()
        db.commit()
        raise AuthError("Session timed out")
    session.last_seen_at = now()
    db.commit()
    return user


def logout(db: Session, token: str) -> None:
    try:
        session = get_session(db, token)
    except AuthError:
        return
    revoke_session(db, session)


def revoke_session(db: Session, session: UserSession) -> None:
    session.revoked_at = now()
    db.commit()


def logout_all(db: Session, user_id: int) -> None:
    from sqlalchemy import update
    db.execute(update(UserSession).where(
        UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
    ).values(revoked_at=now()))
    db.commit()


def reauth(db: Session, token: str, password: str) -> UserSession:
    user = resume(db, token)
    session = get_session(db, token)
    if not is_admin(user):
        raise PermissionError("Admins only")
    try:
        valid = ph.verify(user.password, password)
    except (VerifyMismatchError, InvalidHashError):
        valid = False
    if not valid:
        raise AuthError("Invalid email or password")
    session.reauth_at = now()
    db.commit()
    return session


def is_fresh(session: UserSession) -> bool:
    if session.reauth_at is None:
        return False
    db = object_session(session)
    minutes = int(get_setting(db, "auth.reauth_window_minutes", 10)) if db else int(
        DEFAULT_SETTINGS["auth.reauth_window_minutes"]
    )
    return now() - session.reauth_at <= timedelta(minutes=minutes)

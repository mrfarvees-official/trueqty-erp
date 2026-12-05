"""Persistent application settings and their canonical default values."""
import os
from typing import Any

from sqlalchemy import JSON, String, event, inspect, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from erp.config import load_config
from ..base import Base


DEFAULT_SETTINGS: dict[str, Any] = {
    "app.name": "TrueQty ERP",
    "desktop.startup_minimum_ms": 2800,
    "desktop.maximize_main_window": True,
    "auth.remember_ttl_days": 30,
    "auth.session_ttl_hours": 12,
    "auth.user_idle_timeout_hours": 2,
    "auth.admin_idle_timeout_minutes": 30,
    "auth.reauth_window_minutes": 10,
    "api.cookie_secure": True,
    "api.cors_origins": ["http://localhost:3000", "http://localhost:5173"],
}


def is_production() -> bool:
    """Read the deployment mode from the process environment or configured .env."""
    load_config()
    return os.environ.get("ERP_ENV", "development").strip().lower() in {
        "production", "prod",
    }


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)


def ensure_default_settings(db: Session) -> None:
    """Insert any missing defaults without overwriting mutable values."""
    rows = [{"key": key, "value": value} for key, value in DEFAULT_SETTINGS.items()]
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(pg_insert(Setting).values(rows).on_conflict_do_nothing(index_elements=["key"]))
    elif dialect == "sqlite":
        db.execute(sqlite_insert(Setting).values(rows).on_conflict_do_nothing(index_elements=["key"]))
    else:
        for row in rows:
            if db.scalar(select(Setting.id).where(Setting.key == row["key"])) is None:
                db.add(Setting(**row))
    db.flush()


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is not None:
        return row.value
    return DEFAULT_SETTINGS.get(key, default)


def set_setting(db: Session, key: str, value: Any) -> None:
    """Create or update a value. Existing keys are kept intact in production."""
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        row = Setting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()


def delete_setting(db: Session, key: str) -> bool:
    """Delete a setting in development; production deployments retain keys."""
    if is_production():
        raise PermissionError("Settings keys cannot be deleted in production")
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


@event.listens_for(Session, "before_flush")
def protect_production_setting_keys(session: Session, _flush_context, _instances) -> None:
    if not any(isinstance(row, Setting) for row in (*session.deleted, *session.dirty)):
        return
    if not is_production():
        return
    for row in session.deleted:
        if isinstance(row, Setting):
            raise PermissionError("Settings keys cannot be deleted in production")
    for row in session.dirty:
        if isinstance(row, Setting) and session.is_modified(row, include_collections=False):
            if inspect(row).attrs.key.history.has_changes():
                raise PermissionError("Settings keys cannot be changed in production")


@event.listens_for(Session, "do_orm_execute")
def protect_production_bulk_setting_delete(state) -> None:
    if not state.is_delete or not is_production():
        return
    if getattr(state.statement, "table", None) is Setting.__table__:
        raise PermissionError("Settings keys cannot be deleted in production")

"""HTTP cookie settings; authentication rules live in erp.auth."""
import os

from erp.config import load_config
from erp.auth import (
    DUMMY_HASH, IDLE_ADMIN, IDLE_USER, NORMAL_TTL, REAUTH_WINDOW,
    REMEMBER_TTL, hash_token, now, ph,
)

load_config()
COOKIE = os.environ.get("COOKIE_NAME", "").strip()
if not COOKIE:
    raise RuntimeError("Set COOKIE_NAME in .env")

__all__ = [
    "COOKIE", "DUMMY_HASH", "IDLE_ADMIN", "IDLE_USER",
    "NORMAL_TTL", "REAUTH_WINDOW", "REMEMBER_TTL", "cookie_secure", "hash_token", "now", "ph",
]


def cookie_secure() -> bool:
    load_config()
    configured = os.environ.get("COOKIE_SECURE", "").strip().lower()
    if configured not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
        raise RuntimeError("Set COOKIE_SECURE to true or false in .env")
    secure = configured in {"1", "true", "yes", "on"}
    # Browsers reject SameSite=None cookies without Secure.
    return secure or cookie_samesite() == "none"


def cookie_samesite() -> str:
    load_config()
    configured = os.environ.get("COOKIE_SAMESITE")
    if configured is None:
        raise RuntimeError("Set COOKIE_SAMESITE in .env")
    value = str(configured).strip().lower()
    if value not in {"lax", "strict", "none"}:
        raise ValueError("COOKIE_SAMESITE must be lax, strict, or none")
    return value

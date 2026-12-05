"""HTTP cookie settings; authentication rules live in erp.auth."""
import os

from erp.models.tanancy.setting import DEFAULT_SETTINGS, get_setting
from erp.auth import (
    DUMMY_HASH, IDLE_ADMIN, IDLE_USER, NORMAL_TTL, REAUTH_WINDOW,
    REMEMBER_TTL, hash_token, now, ph,
)

COOKIE = "sid"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", str(DEFAULT_SETTINGS["api.cookie_secure"])).strip().lower() not in {
    "0", "false", "no", "off",
}

__all__ = [
    "COOKIE", "COOKIE_SECURE", "DUMMY_HASH", "IDLE_ADMIN", "IDLE_USER",
    "NORMAL_TTL", "REAUTH_WINDOW", "REMEMBER_TTL", "cookie_secure", "hash_token", "now", "ph",
]


def cookie_secure(db=None) -> bool:
    if "COOKIE_SECURE" in os.environ or db is None:
        return COOKIE_SECURE
    return bool(get_setting(db, "api.cookie_secure", COOKIE_SECURE))

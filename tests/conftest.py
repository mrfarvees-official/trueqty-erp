import os


# Keep imports deterministic when tests run without a developer's ignored .env.
os.environ.setdefault("SESSION_TTL_HOURS", "12")
os.environ.setdefault("SESSION_REMEMBER_TTL_DAYS", "30")
os.environ.setdefault("SESSION_IDLE_TIMEOUT_HOURS", "2")
os.environ.setdefault("ADMIN_SESSION_IDLE_TIMEOUT_MINUTES", "30")
os.environ.setdefault("SESSION_REAUTH_WINDOW_MINUTES", "10")
os.environ.setdefault("COOKIE_NAME", "sid")
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("COOKIE_SAMESITE", "lax")
os.environ.setdefault("CORS_ORIGINS", "")

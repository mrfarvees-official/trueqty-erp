import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from sqlalchemy.engine import URL, make_url


def resolve_env_file() -> Path | None:
    explicit = os.environ.get("ERP_ENV_FILE")
    if explicit:
        return Path(explicit).expanduser().resolve()
    app_env = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "erp" / ".env"
    if app_env.is_file():
        return app_env
    found = find_dotenv(usecwd=True)
    return Path(found).resolve() if found else None


def load_config() -> None:
    env_file = resolve_env_file()
    if env_file:
        load_dotenv(env_file)


def get_database_url(override: str | None = None) -> str:
    load_config()
    url = override or os.environ.get("DATABASE_URL")
    username = os.environ.get("DATABASE_USERNAME")
    password = os.environ.get("DATABASE_PASSWORD")
    if not url:
        if not username or password is None:
            raise RuntimeError(
                "set DATABASE_URL or configure DATABASE_USERNAME and DATABASE_PASSWORD in .env"
            )
        parsed = URL.create(
            "postgresql",
            username=username,
            password=password,
            host=os.environ.get("DATABASE_HOST", "localhost"),
            port=int(os.environ.get("DATABASE_PORT", "5432")),
            database=os.environ.get("DATABASE_NAME", "postgres"),
        )
        return parsed.render_as_string(hide_password=False)

    parsed = make_url(url)
    if username:
        parsed = parsed.set(username=username)
    if password is not None:
        parsed = parsed.set(password=password)
    if parsed.drivername == "postgresql+psycopg":
        parsed = parsed.set(drivername="postgresql")
    return parsed.render_as_string(hide_password=False)


def get_sqlalchemy_url(override: str | None = None) -> str:
    parsed = make_url(get_database_url(override))
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")
    return parsed.render_as_string(hide_password=False)

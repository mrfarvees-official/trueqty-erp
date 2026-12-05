import re
from pathlib import Path


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip()).strip("_").lower()
    if not slug:
        raise ValueError("migration name must contain letters or numbers")
    return slug


def next_number(directory: Path) -> int:
    numbers = []
    for path in directory.glob("[0-9][0-9][0-9][0-9]_*.sql"):
        try:
            numbers.append(int(path.name.split("_", 1)[0]))
        except ValueError:
            continue
    return max(numbers, default=0) + 1


def write_migration(directory: Path, name: str, sql: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{next_number(directory):04d}_{slugify(name)}.sql"
    if path.exists():
        raise FileExistsError(f"migration already exists: {path}")
    path.write_text(sql, encoding="utf-8")
    return path

from dataclasses import dataclass

from alembic.autogenerate import produce_migrations
from alembic.migration import MigrationContext
from sqlalchemy.engine import Connection
from sqlalchemy.dialects.postgresql import ENUM as SqlEnum

from erp.models import Base  # imports all model classes


def _include_object(obj, name, type_, reflected, compare_to) -> bool:
    return not (type_ == "table" and name == "schema_migrations")


@dataclass
class MigrationDiff:
    upgrade_ops: object
    new_enums: list[tuple[str, tuple[str, ...]]]
    added_enum_values: list[tuple[str, str]]

    @property
    def empty(self) -> bool:
        return self.upgrade_ops.is_empty() and not self.new_enums and not self.added_enum_values


def migration_operations(connection: Connection) -> MigrationDiff:
    context = MigrationContext.configure(
        connection,
        opts={"include_object": _include_object, "compare_type": True},
    )
    upgrade_ops = produce_migrations(context, Base.metadata).upgrade_ops
    reflected = connection.exec_driver_sql(
        """SELECT t.typname, e.enumlabel
           FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid
           JOIN pg_namespace n ON n.oid = t.typnamespace
           WHERE n.nspname = current_schema()
           ORDER BY t.typname, e.enumsortorder"""
    ).all()
    database_enums: dict[str, list[str]] = {}
    for type_name, label in reflected:
        database_enums.setdefault(type_name, []).append(label)

    metadata_enums: dict[str, tuple[str, ...]] = {}
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, SqlEnum) and column.type.name:
                metadata_enums[column.type.name] = tuple(column.type.enums)

    new_enums = []
    added_values = []
    for type_name, labels in metadata_enums.items():
        old_labels = database_enums.get(type_name)
        if old_labels is None:
            new_enums.append((type_name, labels))
        else:
            for label in labels:
                if label not in old_labels:
                    added_values.append((type_name, label))
    return MigrationDiff(upgrade_ops, new_enums, added_values)

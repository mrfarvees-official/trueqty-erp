from dataclasses import dataclass

from alembic.autogenerate import produce_migrations
from alembic.migration import MigrationContext
from sqlalchemy.engine import Connection
from sqlalchemy.dialects.postgresql import ENUM as SqlEnum

from erp.models import Base  # imports both model groups

_LEGACY_TENANT_TABLES = {
    "contact", "department", "features", "features_cost", "features_enabled",
    "members", "package_features", "packages", "teams",
}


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


def migration_operations(connection: Connection, metadata=None) -> MigrationDiff:
    metadata = metadata or Base.metadata

    def include_object(obj, name, type_, reflected, compare_to) -> bool:
        if type_ == "table" and name == "schema_migrations":
            return False
        # Older central migration files created these tables before metadata was split.
        if reflected and compare_to is None and type_ == "table" and name in _LEGACY_TENANT_TABLES:
            return False
        owner_table = getattr(obj, "table", None)
        if (
            reflected
            and compare_to is None
            and getattr(owner_table, "name", None) in _LEGACY_TENANT_TABLES
        ):
            return False
        return True

    context = MigrationContext.configure(
        connection,
        opts={"include_object": include_object, "compare_type": True},
    )
    upgrade_ops = produce_migrations(context, metadata).upgrade_ops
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
    for table in metadata.tables.values():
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


def initial_migration_operations(metadata) -> MigrationDiff:
    """Build create-table operations for a new tenant database without a DB URL."""
    from alembic.operations import ops

    create_ops = []
    for table in metadata.sorted_tables:
        create_ops.append(ops.CreateTableOp.from_table(table))
        for index in sorted(table.indexes, key=lambda item: item.name or ""):
            create_ops.append(ops.CreateIndexOp.from_index(index))

    enums: dict[str, tuple[str, ...]] = {}
    for table in metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, SqlEnum) and column.type.name:
                enums[column.type.name] = tuple(column.type.enums)
    return MigrationDiff(
        upgrade_ops=ops.UpgradeOps(ops=create_ops),
        new_enums=list(enums.items()),
        added_enum_values=[],
    )

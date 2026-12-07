from io import StringIO
import re

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import MetaData


def _walk_ops(operation):
    yield operation
    for child in getattr(operation, "ops", ()):
        yield from _walk_ops(child)


def _invoke_ops(operations, operation_group, seen_indexes: set[tuple[str, str]]) -> None:
    from alembic.operations import ops

    for operation in operation_group.ops:
        nested = getattr(operation, "ops", None)
        if nested is not None:
            _invoke_ops(operations, operation, seen_indexes)
        elif isinstance(operation, ops.CreateIndexOp):
            key = (operation.table_name, operation.index_name)
            if key in seen_indexes:
                continue
            seen_indexes.add(key)
            operations.invoke(operation)
        else:
            operations.invoke(operation)


def _tables_created(upgrade_ops):
    from alembic.operations import ops

    return [
        operation.to_table()
        for operation in _walk_ops(upgrade_ops)
        if isinstance(operation, ops.CreateTableOp)
    ]


def _deduplicate_index_statements(sql: str) -> str:
    """Avoid rendering a column index twice for add-column migrations."""
    seen: set[str] = set()
    output = []
    for line in sql.splitlines():
        statement = re.sub(r"\s+", " ", line.strip())
        if statement.startswith(("CREATE INDEX ", "CREATE UNIQUE INDEX ")):
            key = statement.lower()
            if key in seen:
                continue
            seen.add(key)
        output.append(line)
    return "\n".join(output) + "\n"


def render_migration(diff) -> str:
    output = StringIO()
    dialect = postgresql.dialect()
    context = MigrationContext.configure(
        dialect=dialect,
        opts={"as_sql": True, "output_buffer": output, "literal_binds": True},
    )
    operations = Operations(context)
    literal = Text().literal_processor(dialect)
    for type_name, labels in diff.new_enums:
        enum_name = dialect.identifier_preparer.quote(type_name)
        values = ", ".join(literal(label) for label in labels)
        output.write(f"CREATE TYPE {enum_name} AS ENUM ({values});\n")
    for type_name, label in diff.added_enum_values:
        enum_name = dialect.identifier_preparer.quote(type_name)
        value = literal(label)
        output.write(f"ALTER TYPE {enum_name} ADD VALUE {value};\n")
    _invoke_ops(operations, diff.upgrade_ops, set())

    tables = _tables_created(diff.upgrade_ops)
    if tables:
        for table in tables:
            table_name = dialect.identifier_preparer.format_table(table)
            trigger_name = dialect.identifier_preparer.quote(f"{table.name}_updated_at")
            output.write(
                "\nCREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$\n"
                "BEGIN\n    NEW.updated_at = now();\n    RETURN NEW;\nEND;\n"
                "$$ LANGUAGE plpgsql;\n"
            )
            output.write(
                f"CREATE TRIGGER {trigger_name} BEFORE UPDATE ON {table_name} "
                "FOR EACH ROW EXECUTE FUNCTION set_updated_at();\n"
            )
    return "-- generated, review before applying\n\n" + _deduplicate_index_statements(output.getvalue())


def render_initial_migration(metadata: MetaData) -> str:
    """Render a complete initial schema from a declarative metadata collection."""
    from erp.migrate.diff import initial_migration_operations

    return render_migration(initial_migration_operations(metadata))

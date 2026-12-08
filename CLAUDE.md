# Repository instructions

Follow the shared repository rules in [`AGENTS.md`](AGENTS.md), especially the
requirement to source credentials and critical runtime configuration from
`.env`/environment variables. Never hardcode secrets or read database, session,
cookie, or CORS configuration from database settings. Keep `.env.example`
updated with non-secret configuration defaults.

Seed credentials and the database URL must come from `.env`; do not add command-
line overrides, built-in password fallbacks, or password output.

Keep auth and tenant registration in shared `models/tenancy`; tenant-owned
models belong in `models/isolated` with isolated metadata and no cross-database
foreign keys. Tenant database credentials come from shared `.env` settings.

Put idempotent repairs for missing defaults in `src/erp/backfill.py`, including
defaults needed by existing or seeded databases/tables. `erp backfill [company]`
applies central migrations, provisions a missing tenant database when permitted,
applies tenant migrations, and repairs defaults; without a company it processes
all registered companies and reports failures. Preserve existing user-managed
values. Every new feature must be registered in the catalog
(`src/erp/models/catalog/definitions.py`): check it for needed updates when
implementing a feature. `ensure_feature_catalog` in `src/erp/backfill.py` syncs
the catalog into each client tenant during `erp backfill`, inserting only what is
missing and preserving user-managed values.
The owner company's isolated database is separate: its migration SQL belongs
only in `migrations/parent/*.sql` (models on `ParentBase`, generated with
`erp makemigration parent <name>`) and is never mixed with tenant migrations.
Tenant migration SQL files belong in `migrations/tenants/*.sql` and are
generated with `erp makemigration tenant <name>` and applied with
`erp up tenant [company]`.

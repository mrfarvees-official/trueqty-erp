# trueqty-erp

`erp` manages numbered PostgreSQL SQL migrations and can generate migration SQL
from the SQLAlchemy models in `src/erp/models`.

Configure `.env` with `DATABASE_URL`. Optional `DATABASE_USERNAME` and
`DATABASE_PASSWORD` values override credentials embedded in the URL.

```sh
erp makemigration init
erp status
erp up --dry-run
erp up
```

`makemigration` compares `Base.metadata` with the live database, refuses to run
while existing migration files are unapplied, and writes a numbered SQL file
under `migrations/`. Review generated SQL before running `erp up`.

## REST API

The API exposes its current routes at `/auth`, `/admin`, and `/health`. Version 1
is also available under `/api/v1`; its OpenAPI document and interactive docs are
at `/api/v1/openapi.json` and `/api/v1/docs`.

Configure browser origins with the comma-separated `CORS_ORIGINS` environment
variable; `.env.example` lists the local development origins. Login
creates a database-backed session, returns a bearer token, and sets an `HttpOnly`
cookie (named `sid` by default). Authenticated clients can list their sessions at
`/api/v1/auth/sessions` and revoke one with `DELETE /api/v1/auth/sessions/{id}`.
Responses include an `X-Request-ID` and baseline browser security headers.

For a frontend on a different site over HTTPS, set `COOKIE_SAMESITE=none` and
`COOKIE_SECURE=true`, list the exact frontend origin in `CORS_ORIGINS`, and have
the browser send requests with credentials enabled. Cookie and session limits
are controlled by the `COOKIE_*` and `SESSION_*` variables in `.env.example`.
The `erp seed` command creates the owner company (`ERP_SEED_COMPANY_NAME`,
default `TrueQty`) that manages all client companies, plus its administrator from
`ERP_SEED_ADMIN_USERNAME`/`ERP_SEED_ADMIN_EMAIL`/`ERP_SEED_ADMIN_PASSWORD` in
`.env`. It never prints the password.

## Database-per-tenant setup

`DATABASE_URL` names the shared control-plane PostgreSQL database. Authentication
users, roles, sessions, settings, and the `Business` database registry remain in
that database. Tenant-owned entities live under `erp.models.isolated` and use a
separate SQLAlchemy metadata collection installed into every tenant database.
`companies` and `branches` remain in the control plane because login identity
and existing user references depend on them.

The control plane stores a validated `database_name` per business. Tenant URLs
are built by replacing the database component of `DATABASE_URL`; credentials
remain in environment configuration and are never stored in tenant rows. Tenant
databases must be provisioned on that PostgreSQL server and granted to the
configured database user. Migration `0008` registers pre-existing companies as
`tenant_<company_id>` and assigns existing users to their registered business.
`erp backfill` names new tenant databases `trueqty_<company>` (the company name
lowercased to `a-z0-9_`, with `_<company_id>` appended on a collision), including
the owner company; `ERP_SEED_TENANT_DATABASE_NAME` can override the owner's name.


Configure `TENANT_ENGINE_CACHE_SIZE`, `TENANT_DB_POOL_SIZE`,
`TENANT_DB_MAX_OVERFLOW`, and `TENANT_DB_POOL_TIMEOUT` in `.env`. The cache is
bounded and disposes evicted engines. With the example settings, the application
can hold up to 32 tenant pools, each with two base connections and up to three
overflow connections.

Migration commands keep central and isolated schemas separate:

```sh
erp up                         # shared control-plane migrations
erp makemigration tenant tenant_schema --bootstrap
erp up tenant                  # apply tenant migrations to every company
erp up tenant 1                # apply tenant migrations to company ID 1
erp up --scope all             # central migrations, then every tenant DB
erp status --scope tenants     # per-tenant checksums and pending state
erp backfill                   # provision missing DBs and repair all companies
erp backfill 1                 # backfill one company by ID or exact name
```

Tenant SQL files live in `migrations/tenants/*.sql`. `erp makemigration tenant
<name>` compares isolated model metadata against a registered tenant database;
use `--tenant-id` to choose a specific comparison database. A bootstrap schema
can be generated with `erp makemigration tenant <name> --bootstrap`. Each tenant
database tracks its own `schema_migrations` table. `erp up tenant [company]`
applies pending SQL migrations without provisioning databases. `erp backfill
[company]` first applies central migrations, repairs missing shared defaults,
creates a missing tenant database when the configured PostgreSQL role has
permission, applies tenant migrations, and runs idempotent tenant default-data
repairs from `src/erp/backfill.py`. The no-argument form processes all companies
and reports failures rather than skipping them.

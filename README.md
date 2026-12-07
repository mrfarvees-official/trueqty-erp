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
The `erp seed` command requires `ERP_SEED_ADMIN_PASSWORD` from `.env` and does
not print the password.

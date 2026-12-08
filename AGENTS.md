# Repository instructions

## Configuration and secrets

- Read credentials and critical runtime configuration from the repository's
  `.env` file through `erp.config.load_config()` and environment variables.
- Never hardcode credentials, tokens, database URLs, hostnames, origins, cookie
  policy, session lifetimes, or other deployment-specific security settings.
- Keep `.env` untracked and secret; update `.env.example` with placeholder or
  non-secret defaults whenever configuration keys change.
- Seed credentials must come from `.env`; never provide a built-in password
  fallback or print passwords to command output.
- Database, session, cookie, and CORS configuration must have one environment
  variable source of truth. Do not read those values from database settings.
- Runtime and seed credentials are loaded from `.env`; do not add command-line
  credential or database URL overrides.
- For browser clients on a different site, use HTTPS, `COOKIE_SAMESITE=none`,
  `COOKIE_SECURE=true`, explicit `CORS_ORIGINS`, and credentialed requests.
- Keep authentication, tenant registration, and tenant database names in the
  shared `tenancy` models. Tenant-owned records belong under `models/isolated`
  and must use isolated metadata with no foreign keys to global tables.
- Tenant database credentials come from shared `.env` database credentials;
  only the validated database name belongs in the central tenant registry.
- When a new default row, default setting, or repair for an existing seeded
  database/table is needed, add an idempotent ensure routine to `src/erp/backfill.py`.
  Do not rely only on fresh-install seed code. `erp backfill [company]` must
  apply central migrations, ensure missing shared defaults, provision a missing
  tenant database when database permissions allow it, apply that tenant's
  migrations, and run tenant default repairs. `erp backfill` performs this for
  every registered company and reports failures.
- Every new product feature must be registered in the canonical catalog,
  `src/erp/models/catalog/definitions.py` (`FEATURES`, `PACKAGES`), in the same
  change that implements it. When adding a feature, check the catalog for what
  needs updating (the feature, its parent/sub-feature, package membership,
  initial price) and update it there. `ensure_feature_catalog` in
  `src/erp/backfill.py` syncs the catalog into every client tenant on
  `erp backfill`; it inserts only what is missing and must never overwrite
  user-managed prices, discounts or enablement, or revive soft-deleted rows.
  Extend that routine (not ad-hoc seed code) if the catalog gains new kinds of
  rows.
- The owner (parent) company's isolated database has a different schema and
  its SQL belongs only in `migrations/parent/*.sql` (models on `ParentBase`),
  generated with `erp makemigration parent <name>`. Never mix parent and
  client tenant migrations: the owner database only receives `parent`, client
  databases only receive `tenants`.
- Tenant SQL migrations belong in `migrations/tenants/*.sql`, are generated
  with `erp makemigration tenant <name>`, and are applied with
  `erp up tenant [company]`. Keep backfills idempotent and preserve existing
  user-managed values.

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

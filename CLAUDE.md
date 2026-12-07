# Repository instructions

Follow the shared repository rules in [`AGENTS.md`](AGENTS.md), especially the
requirement to source credentials and critical runtime configuration from
`.env`/environment variables. Never hardcode secrets or read database, session,
cookie, or CORS configuration from database settings. Keep `.env.example`
updated with non-secret configuration defaults.

Seed credentials and the database URL must come from `.env`; do not add command-
line overrides, built-in password fallbacks, or password output.

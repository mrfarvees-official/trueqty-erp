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


Seeded company: TrueQty Demo Company
Seeded branch: Head Office
Admin username: admin
Admin email: admin@trueqty.locale
Admin password: ChangeMe123!
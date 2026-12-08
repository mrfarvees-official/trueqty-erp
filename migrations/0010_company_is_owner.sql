-- Mark the single owner company (the operator that manages all client companies).
ALTER TABLE companies ADD COLUMN is_owner BOOLEAN NOT NULL DEFAULT FALSE;

-- At most one owner company may exist.
CREATE UNIQUE INDEX uq_companies_single_owner ON companies (is_owner) WHERE is_owner;

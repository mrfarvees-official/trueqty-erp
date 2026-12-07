-- Add per-tenant database registration to the shared control-plane schema.
ALTER TABLE businesses ALTER COLUMN name TYPE VARCHAR(255);
ALTER TABLE businesses ADD COLUMN database_name VARCHAR(63);

INSERT INTO businesses (company_id, name, database_name)
SELECT c.id, c.name, 'tenant_' || c.id::text
FROM companies AS c
WHERE NOT EXISTS (
    SELECT 1 FROM businesses AS b WHERE b.company_id = c.id
);

UPDATE businesses
SET database_name = 'tenant_' || id::text
WHERE database_name IS NULL;

ALTER TABLE businesses ALTER COLUMN database_name SET NOT NULL;
ALTER TABLE businesses
    ADD CONSTRAINT uq_businesses_database_name UNIQUE (database_name);

UPDATE users AS u
SET business_id = (
    SELECT b.id
    FROM businesses AS b
    WHERE b.company_id = u.company_id
    ORDER BY b.id
    LIMIT 1
)
WHERE u.business_id IS NULL;

ALTER TABLE users DROP CONSTRAINT fk_users_business_id_businesses;
ALTER TABLE users
    ADD CONSTRAINT fk_users_business_id_businesses
    FOREIGN KEY (business_id) REFERENCES businesses (id) ON DELETE SET NULL;

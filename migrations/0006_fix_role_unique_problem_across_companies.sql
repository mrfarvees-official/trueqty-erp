-- generated, review before applying

ALTER TABLE roles DROP CONSTRAINT uq_roles_name;

ALTER TABLE roles ADD CONSTRAINT uq_roles_company_name UNIQUE (company_id, name);


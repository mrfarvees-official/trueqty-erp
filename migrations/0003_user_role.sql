-- generated, reviewed for nullable compatibility with existing users

ALTER TABLE users ADD COLUMN role_id BIGINT;

ALTER TABLE users
    ADD CONSTRAINT fk_users_role_id_roles
    FOREIGN KEY (role_id) REFERENCES roles (id);

CREATE INDEX ix_users_role_id ON users (role_id);

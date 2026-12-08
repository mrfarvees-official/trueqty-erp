-- Enum types used by 0001 onward. Idempotent so databases that already have them are unaffected.
DO $$ BEGIN
    CREATE TYPE company_status AS ENUM ('live', 'stopped');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE branch_status AS ENUM ('live', 'stopped');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE user_status AS ENUM ('active', 'suspended');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

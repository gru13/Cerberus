-- Intent: Replace every schema of the application with an empty schema public.
-- pg_dump 18 never writes CREATE SCHEMA public, so this file creates it.
SET lock_timeout = '30s';
DO $$
DECLARE
    name text;
BEGIN
    FOR name IN
        SELECT nspname FROM pg_namespace
        WHERE nspname NOT LIKE 'pg\_%' AND nspname <> 'information_schema'
    LOOP
        EXECUTE format('DROP SCHEMA %I CASCADE', name);
    END LOOP;
END
$$;
CREATE SCHEMA public;

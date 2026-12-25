-- Intent: Give the schema public the state of a new database.
-- A later pg_dump then writes no CREATE SCHEMA public line.
ALTER SCHEMA public OWNER TO pg_database_owner;
COMMENT ON SCHEMA public IS 'standard public schema';
GRANT USAGE ON SCHEMA public TO PUBLIC;

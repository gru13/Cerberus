-- Intent: Count the other client sessions of this database.
-- backend_type is NULL for a session of a different role, so NULL counts as a client.
SELECT count(*)
FROM pg_stat_activity
WHERE datname = current_database()
  AND pid <> pg_backend_pid()
  AND coalesce(backend_type, 'client backend') = 'client backend'

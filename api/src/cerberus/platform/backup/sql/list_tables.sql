-- Intent: List every table of the application, with a safe quoted name.
SELECT format('%I.%I', schemaname, tablename) AS name, schemaname, tablename
FROM pg_tables
WHERE schemaname NOT LIKE 'pg\_%' AND schemaname <> 'information_schema'
ORDER BY 1

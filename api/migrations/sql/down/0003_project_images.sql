-- Intent: Remove the image and test columns. This deletes the build results.

-- Why: the old status check has no `available`. These versions have valid files and, without
-- the columns, no build, so they become `registered` and the next sync builds them.
UPDATE project_versions SET status = 'registered', updated_at = now() WHERE status = 'available';

ALTER TABLE project_versions
    DROP CONSTRAINT ck_project_versions_image_present,
    DROP CONSTRAINT ck_project_versions_status_valid,
    ADD CONSTRAINT ck_project_versions_status_valid CHECK (status IN ('registered', 'broken')),
    DROP COLUMN image_id,
    DROP COLUMN test_count,
    DROP COLUMN test_runtime_s,
    DROP COLUMN built_at;

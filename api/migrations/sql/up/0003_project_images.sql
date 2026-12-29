-- Intent: Add the image and test columns of a project version, and the status `available`.
-- The names must match NAMING_CONVENTION in cerberus/platform/db/base.py.

ALTER TABLE project_versions
    ADD COLUMN image_id       text,
    ADD COLUMN test_count     integer,
    ADD COLUMN test_runtime_s double precision,
    ADD COLUMN built_at       timestamptz,
    DROP CONSTRAINT ck_project_versions_status_valid,
    ADD CONSTRAINT ck_project_versions_status_valid
        CHECK (status IN ('registered', 'available', 'broken')),
    ADD CONSTRAINT ck_project_versions_image_present
        CHECK (status <> 'available' OR (image_id IS NOT NULL AND test_count IS NOT NULL
            AND test_runtime_s IS NOT NULL AND built_at IS NOT NULL));

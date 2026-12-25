-- Intent: Create the tables of projects and project versions.
-- The names must match NAMING_CONVENTION in cerberus/platform/db/base.py.

CREATE TABLE projects (
    id          uuid         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    org_id      uuid         NOT NULL,
    user_id     uuid         NOT NULL,
    name        varchar(50)  NOT NULL,
    removed     boolean      NOT NULL DEFAULT false,

    CONSTRAINT pk_projects PRIMARY KEY (id),
    CONSTRAINT uq_projects_org_id_name UNIQUE (org_id, name),
    CONSTRAINT fk_projects_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (id),
    CONSTRAINT fk_projects_user_id_users FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX ix_projects_org_id ON projects (org_id);
CREATE INDEX ix_projects_user_id ON projects (user_id);

CREATE TABLE project_versions (
    id          uuid         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    org_id      uuid         NOT NULL,
    user_id     uuid         NOT NULL,
    project_id  uuid         NOT NULL,
    version_no  integer      NOT NULL,
    repo_url    text         NOT NULL,
    repo_path   text         NOT NULL,
    commit_sha  varchar(40)  NOT NULL,
    config      jsonb,
    tasks       jsonb,
    status      text         NOT NULL,
    failure     text,

    CONSTRAINT pk_project_versions PRIMARY KEY (id),
    CONSTRAINT uq_project_versions_project_id_version_no UNIQUE (project_id, version_no),
    CONSTRAINT uq_project_versions_project_id_commit_sha UNIQUE (project_id, commit_sha),
    CONSTRAINT fk_project_versions_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (id),
    CONSTRAINT fk_project_versions_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_project_versions_project_id_projects
        FOREIGN KEY (project_id) REFERENCES projects (id),
    CONSTRAINT ck_project_versions_status_valid CHECK (status IN ('registered', 'broken')),
    CONSTRAINT ck_project_versions_failure_matches
        CHECK ((status = 'broken') = (failure IS NOT NULL)),
    CONSTRAINT ck_project_versions_files_present
        CHECK (status = 'broken' OR (config IS NOT NULL AND tasks IS NOT NULL))
);

CREATE INDEX ix_project_versions_org_id ON project_versions (org_id);
CREATE INDEX ix_project_versions_user_id ON project_versions (user_id);

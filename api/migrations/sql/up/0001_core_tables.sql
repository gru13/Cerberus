-- Intent: Create the core tables (orgs, users, memberships, settings).
-- The names must match NAMING_CONVENTION in cerberus/platform/db/base.py.

CREATE TABLE orgs (
    id          uuid         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    slug        varchar(63)  NOT NULL,
    name        varchar(200) NOT NULL,

    CONSTRAINT pk_orgs PRIMARY KEY (id),
    CONSTRAINT uq_orgs_slug UNIQUE (slug)
);

CREATE TABLE users (
    id            uuid         NOT NULL,
    created_at    timestamptz  NOT NULL DEFAULT now(),
    updated_at    timestamptz  NOT NULL DEFAULT now(),
    handle        varchar(63)  NOT NULL,
    display_name  varchar(200) NOT NULL,
    email         varchar(320),

    CONSTRAINT pk_users PRIMARY KEY (id),
    CONSTRAINT uq_users_handle UNIQUE (handle)
);

CREATE TABLE memberships (
    id          uuid         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    org_id      uuid         NOT NULL,
    user_id     uuid         NOT NULL,
    roles       text[]       NOT NULL,

    CONSTRAINT pk_memberships PRIMARY KEY (id),
    CONSTRAINT uq_memberships_org_id_user_id UNIQUE (org_id, user_id),
    CONSTRAINT fk_memberships_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (id),
    CONSTRAINT fk_memberships_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    -- Each known role counts one time, so an unknown, double, or NULL item breaks the sum.
    CONSTRAINT ck_memberships_roles_valid CHECK (
        cardinality(roles) > 0
        AND cardinality(roles) =
              (array_position(roles, 'learner') IS NOT NULL)::int
            + (array_position(roles, 'author') IS NOT NULL)::int
            + (array_position(roles, 'admin') IS NOT NULL)::int
    )
);

CREATE INDEX ix_memberships_org_id ON memberships (org_id);
CREATE INDEX ix_memberships_user_id ON memberships (user_id);

CREATE TABLE settings (
    id          uuid         NOT NULL,
    created_at  timestamptz  NOT NULL DEFAULT now(),
    updated_at  timestamptz  NOT NULL DEFAULT now(),
    org_id      uuid         NOT NULL,
    user_id     uuid         NOT NULL,
    key         varchar(200) NOT NULL,
    value       jsonb        NOT NULL,

    CONSTRAINT pk_settings PRIMARY KEY (id),
    CONSTRAINT uq_settings_org_id_user_id_key UNIQUE (org_id, user_id, key),
    CONSTRAINT fk_settings_org_id_orgs FOREIGN KEY (org_id) REFERENCES orgs (id),
    CONSTRAINT fk_settings_user_id_users FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX ix_settings_org_id ON settings (org_id);
CREATE INDEX ix_settings_user_id ON settings (user_id);

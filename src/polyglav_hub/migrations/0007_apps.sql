CREATE TABLE apps (
    id TEXT PRIMARY KEY,
    definition_key TEXT NOT NULL UNIQUE,
    install_origin TEXT NOT NULL
        CHECK (install_origin IN ('catalog', 'archive')),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    join_policy TEXT NOT NULL DEFAULT 'invite_only'
        CHECK (join_policy IN ('invite_only', 'open')),
    owner_id TEXT REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX apps_slug_idx ON apps (slug);
CREATE INDEX apps_owner_idx ON apps (owner_id);

CREATE TABLE memberships (
    app_id TEXT NOT NULL REFERENCES apps(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'guest')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (app_id, user_id)
);

CREATE INDEX memberships_user_idx ON memberships (user_id, app_id);

CREATE TABLE hub_roles (
    id TEXT PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_system INTEGER NOT NULL DEFAULT 0 CHECK (is_system IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE hub_role_permissions (
    role_id TEXT NOT NULL REFERENCES hub_roles(id),
    permission TEXT NOT NULL,
    PRIMARY KEY (role_id, permission)
);

CREATE TABLE user_hub_roles (
    user_id TEXT NOT NULL REFERENCES users(id),
    role_id TEXT NOT NULL REFERENCES hub_roles(id),
    assigned_by TEXT REFERENCES users(id),
    assigned_at TEXT NOT NULL,
    PRIMARY KEY (user_id, role_id)
);

CREATE INDEX user_hub_roles_role_idx ON user_hub_roles (role_id);

INSERT INTO hub_roles (id, key, name, description, is_system, created_at, updated_at)
VALUES
    ('0f0f0f0f-0000-4000-8000-000000000001', 'administrator', 'Administrator', 'Full hub administration access.', 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'),
    ('0f0f0f0f-0000-4000-8000-000000000002', 'member', 'Member', 'Regular hub account with no administrative permissions.', 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');

INSERT INTO hub_role_permissions (role_id, permission)
VALUES
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.settings.read'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.settings.manage'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.users.read'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.users.manage'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.roles.read'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.roles.manage'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.packages.read'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.packages.manage'),
    ('0f0f0f0f-0000-4000-8000-000000000001', 'hub.apps.install');

INSERT INTO user_hub_roles (user_id, role_id, assigned_by, assigned_at)
SELECT users.id, '0f0f0f0f-0000-4000-8000-000000000002', NULL, '2026-01-01T00:00:00+00:00'
FROM users;

INSERT OR IGNORE INTO user_hub_roles (user_id, role_id, assigned_by, assigned_at)
SELECT users.id, '0f0f0f0f-0000-4000-8000-000000000001', NULL, '2026-01-01T00:00:00+00:00'
FROM users WHERE users.is_admin = 1;

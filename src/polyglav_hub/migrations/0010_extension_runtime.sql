CREATE TABLE packages (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    api_version INTEGER NOT NULL,
    kernel_version TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT 'layers',
    entry TEXT NOT NULL,
    migrations_path TEXT NOT NULL DEFAULT '',
    manifest_path TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'distribution'
        CHECK (source IN ('distribution', 'local')),
    distribution TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE modules (
    key TEXT PRIMARY KEY,
    package_key TEXT NOT NULL REFERENCES packages(key),
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    manifest_json TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX modules_package_idx ON modules (package_key);

CREATE TABLE app_definitions (
    key TEXT PRIMARY KEY,
    package_key TEXT NOT NULL REFERENCES packages(key),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    version TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT 'layers',
    join_policy TEXT NOT NULL DEFAULT 'invite_only'
        CHECK (join_policy IN ('invite_only', 'open')),
    manifest_json TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX app_definitions_package_idx ON app_definitions (package_key);
CREATE INDEX app_definitions_slug_idx ON app_definitions (slug);

CREATE TABLE extension_dependencies (
    owner_kind TEXT NOT NULL
        CHECK (owner_kind IN ('module', 'app_definition', 'app')),
    owner_key TEXT NOT NULL,
    dependency_key TEXT NOT NULL,
    version_constraint TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner_kind, owner_key, dependency_key)
);


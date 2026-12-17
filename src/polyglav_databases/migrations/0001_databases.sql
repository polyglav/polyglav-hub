CREATE TABLE databases (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    title TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'database',
    description TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX databases_app_idx ON databases (app_id, deleted_at);

CREATE TABLE database_attributes (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    database_id TEXT NOT NULL REFERENCES databases(id),
    key TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (app_id, database_id, key)
);
CREATE INDEX database_attributes_database_idx
    ON database_attributes (app_id, database_id, position);

CREATE TABLE database_views (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    database_id TEXT NOT NULL REFERENCES databases(id),
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX database_views_database_idx
    ON database_views (app_id, database_id, position);

CREATE TABLE database_records (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    database_id TEXT NOT NULL REFERENCES databases(id),
    title TEXT NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX database_records_database_idx
    ON database_records (app_id, database_id, deleted_at, created_at);

CREATE TABLE database_relations (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    database_id TEXT NOT NULL REFERENCES databases(id),
    record_id TEXT NOT NULL REFERENCES database_records(id),
    attribute_id TEXT NOT NULL REFERENCES database_attributes(id),
    target_record_id TEXT NOT NULL REFERENCES database_records(id),
    position INTEGER NOT NULL DEFAULT 0,
    UNIQUE (record_id, attribute_id, target_record_id)
);
CREATE INDEX database_relations_record_idx
    ON database_relations (app_id, record_id, attribute_id);
CREATE INDEX database_relations_target_idx
    ON database_relations (app_id, target_record_id);

CREATE TABLE database_page_references (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    database_id TEXT NOT NULL REFERENCES databases(id),
    record_id TEXT NOT NULL REFERENCES database_records(id),
    attribute_id TEXT NOT NULL REFERENCES database_attributes(id),
    target_app_id TEXT NOT NULL,
    target_page_id TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    UNIQUE (record_id, attribute_id, target_page_id)
);
CREATE INDEX database_page_references_record_idx
    ON database_page_references (app_id, record_id, attribute_id);

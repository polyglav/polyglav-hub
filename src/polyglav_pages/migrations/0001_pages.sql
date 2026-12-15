CREATE TABLE page_kinds (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    key TEXT NOT NULL,
    name TEXT NOT NULL,
    schema_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (app_id, key)
);
CREATE TABLE pages (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    parent_id TEXT REFERENCES pages(id),
    title TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'note',
    kind TEXT NOT NULL DEFAULT 'document',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    position INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);
CREATE INDEX pages_app_idx ON pages (app_id, parent_id, position);
CREATE TABLE page_links (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    source_page_id TEXT NOT NULL REFERENCES pages(id),
    target_page_id TEXT NOT NULL REFERENCES pages(id),
    source_block_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX page_links_target_idx ON page_links (app_id, target_page_id);
CREATE INDEX page_links_source_idx ON page_links (app_id, source_page_id);

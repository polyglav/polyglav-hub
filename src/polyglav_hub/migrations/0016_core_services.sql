CREATE TABLE comments (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    anchor_json TEXT NOT NULL DEFAULT '{}',
    parent_id TEXT REFERENCES comments(id),
    author_id TEXT NOT NULL REFERENCES users(id),
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);

CREATE INDEX comments_target_idx
    ON comments (app_id, target_type, target_id, created_at);
CREATE INDEX comments_parent_idx ON comments (parent_id);

CREATE TABLE comment_mentions (
    comment_id TEXT NOT NULL REFERENCES comments(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    PRIMARY KEY (comment_id, user_id)
);

CREATE TABLE files (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    sha256 TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    uploaded_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id)
);

CREATE INDEX files_app_idx ON files (app_id, created_at);

CREATE TABLE comment_attachments (
    comment_id TEXT NOT NULL REFERENCES comments(id),
    file_id TEXT NOT NULL REFERENCES files(id),
    attached_by TEXT REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (comment_id, file_id)
);

CREATE INDEX comment_attachments_file_idx ON comment_attachments (file_id);

CREATE TABLE notifications (
    id TEXT PRIMARY KEY,
    app_id TEXT REFERENCES apps(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    actor_id TEXT REFERENCES users(id),
    entity_type TEXT,
    entity_id TEXT,
    read_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX notifications_user_idx
    ON notifications (user_id, read_at, created_at);
CREATE INDEX notifications_app_idx ON notifications (app_id, created_at);

CREATE TABLE revisions (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    revision_number INTEGER NOT NULL,
    data_json TEXT NOT NULL,
    actor_id TEXT REFERENCES users(id),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (app_id, target_type, target_id, revision_number)
);

CREATE INDEX revisions_target_idx
    ON revisions (app_id, target_type, target_id, revision_number);

CREATE TABLE trash_entries (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    title TEXT NOT NULL,
    deleted_by TEXT REFERENCES users(id),
    deleted_at TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (app_id, entity_type, entity_id)
);

CREATE INDEX trash_app_idx ON trash_entries (app_id, deleted_at);

CREATE TABLE search_documents (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE INDEX search_docs_app_idx ON search_documents (app_id, source_type);

CREATE VIRTUAL TABLE search_fts USING fts5(
    source_type,
    source_id UNINDEXED,
    app_id UNINDEXED,
    title,
    body,
    url UNINDEXED
);

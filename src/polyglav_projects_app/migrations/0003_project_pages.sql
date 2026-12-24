CREATE TABLE project_pages (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    project_id TEXT REFERENCES project_projects(id),
    page_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id),
    UNIQUE (app_id, page_id)
);
CREATE INDEX project_pages_project_idx
    ON project_pages (app_id, project_id, kind, deleted_at);

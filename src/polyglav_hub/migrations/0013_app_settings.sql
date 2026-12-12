CREATE TABLE app_settings (
    app_id TEXT NOT NULL REFERENCES apps(id),
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_by TEXT REFERENCES users(id),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (app_id, key)
);

CREATE INDEX app_settings_app_idx ON app_settings (app_id);

ALTER TABLE apps ADD COLUMN disabled_at TEXT;
ALTER TABLE apps ADD COLUMN disabled_by TEXT REFERENCES users(id);

CREATE TABLE app_visibility (
    app_id TEXT NOT NULL REFERENCES apps(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    visible INTEGER NOT NULL DEFAULT 1 CHECK (visible IN (0, 1)),
    updated_by TEXT REFERENCES users(id),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (app_id, user_id)
);

CREATE INDEX app_visibility_user_idx ON app_visibility (user_id, visible);

CREATE TABLE app_access_requests (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    message TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'denied', 'cancelled')),
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT REFERENCES users(id)
);

CREATE INDEX app_access_requests_app_idx ON app_access_requests (app_id, status, created_at);
CREATE INDEX app_access_requests_user_idx ON app_access_requests (user_id, status);
CREATE UNIQUE INDEX app_access_requests_one_pending_idx
    ON app_access_requests (app_id, user_id)
    WHERE status = 'pending';

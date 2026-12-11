CREATE TABLE invitations (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'member', 'guest')),
    invited_by TEXT REFERENCES users(id),
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    accepted_at TEXT,
    accepted_by TEXT REFERENCES users(id),
    revoked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX invitations_app_idx ON invitations (app_id, created_at);
CREATE INDEX invitations_email_idx ON invitations (app_id, email);

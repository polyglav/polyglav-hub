CREATE TABLE user_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    ip_address TEXT,
    user_agent TEXT
);

CREATE INDEX user_sessions_user_idx ON user_sessions (user_id, expires_at);
CREATE INDEX user_sessions_token_idx ON user_sessions (token_hash);

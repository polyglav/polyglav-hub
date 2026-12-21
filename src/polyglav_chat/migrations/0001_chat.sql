CREATE TABLE chat_agent_profiles (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    app_key TEXT NOT NULL DEFAULT 'chat',
    provider TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'read' CHECK (mode IN ('read', 'write')),
    system_prompt TEXT NOT NULL DEFAULT '',
    temperature REAL NOT NULL DEFAULT 0.2,
    max_tokens INTEGER NOT NULL DEFAULT 2048,
    reasoning TEXT NOT NULL DEFAULT 'medium',
    web_search INTEGER NOT NULL DEFAULT 0 CHECK (web_search IN (0, 1)),
    handoffs_enabled INTEGER NOT NULL DEFAULT 1 CHECK (handoffs_enabled IN (0, 1)),
    team_creation_enabled INTEGER NOT NULL DEFAULT 0 CHECK (team_creation_enabled IN (0, 1)),
    handoff_permission TEXT NOT NULL DEFAULT 'ask' CHECK (handoff_permission IN ('allow', 'ask', 'deny')),
    catalog_permission TEXT NOT NULL DEFAULT 'ask' CHECK (catalog_permission IN ('allow', 'ask', 'deny')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (app_id, app_key)
);

CREATE TABLE chat_sessions (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    app_key TEXT NOT NULL DEFAULT 'chat',
    user_id TEXT NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'app' CHECK (scope IN ('app', 'global', 'web')),
    context_app_id TEXT REFERENCES apps(id),
    deleted_at TEXT,
    deleted_by TEXT REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (id, app_id)
);

CREATE INDEX chat_sessions_app_user_idx ON chat_sessions (app_id, user_id, deleted_at, updated_at);

CREATE TABLE chat_turns (
    id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL REFERENCES apps(id),
    app_key TEXT NOT NULL DEFAULT 'chat',
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id),
    prompt TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    thinking TEXT NOT NULL DEFAULT '',
    tools_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'error', 'cancelled', 'interrupted')),
    error TEXT NOT NULL DEFAULT '',
    usage_json TEXT NOT NULL DEFAULT '{}',
    cost REAL NOT NULL DEFAULT 0,
    model TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'read',
    created_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY (session_id, app_id) REFERENCES chat_sessions(id, app_id)
);

CREATE INDEX chat_turns_session_idx ON chat_turns (app_id, session_id, created_at);

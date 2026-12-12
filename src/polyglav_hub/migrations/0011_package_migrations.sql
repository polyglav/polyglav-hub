CREATE TABLE package_migrations (
    owner_key TEXT NOT NULL,
    version TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    execution_ms INTEGER NOT NULL,
    PRIMARY KEY (owner_key, version)
);

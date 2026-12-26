# Operations

Status: operational guidance for v0.12.0 on top of v0.11.0. Identity, hub RBAC roles and user management, app catalog and shell, core services, Blocks and Pages modules and apps, the Databases module and app, archive flows, the Chat module with embedded Polyglav runtime and assistant scopes, and the Polyglav app are available. The interactive product demo is available at `demo/index.html`.

## Configuration

Configuration resolves in this order:

1. Built-in defaults in `src/polyglav_hub/config.py`.
2. TOML values from the configuration file. The default path is `config.toml` in the working directory. Override it with `POLYGLAV_HUB_CONFIG` or the `--config` CLI argument where supported.
3. Environment variables prefixed `POLYGLAV_HUB_` using uppercase configuration keys.

Keys in TOML are lowercase. Environment variables use uppercase after the prefix. Booleans accept true, yes, on, and 1 or false, no, off, 0, and empty values. Invalid booleans raise a clear configuration error during startup.

Core keys:

| Key | Default | Purpose |
|---|---|---|
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `8080` | Bind port |
| `DEBUG` | `false` | Development debug mode |
| `LOG_LEVEL` | `INFO` | Application log level |
| `DATA_DIR` | `data` | Runtime data directory |
| `DATABASE` | `<DATA_DIR>/hub.sqlite3` | SQLite database path |
| `BASE_URL` | `http://127.0.0.1:8080` | Public base URL used in links |
| `SECRET_KEY` | development placeholder | Session and token signing secret |
| `ALLOW_REGISTRATION` | `true` | Whether open registration is allowed |
| `TRUST_PROXY_HEADERS` | `false` | Trust one reverse proxy hop |
| `SESSION_COOKIE_SECURE` | `false` | Secure session cookie flag |
| `PREFER_SECURE_URLS` | `false` | Prefer HTTPS URLs and HSTS |
| `WEB_SEARCH_URL` | empty | Optional web search endpoint |
| `WEB_SEARCH_TOKEN` | empty | Optional web search bearer token |
| `PACKAGES_DIRS` | empty | Optional explicit local package directories for development; installed distributions are discovered through entry points |

`config.toml` is ignored by git. Commit `config.example.toml` changes when adding keys. Never commit real secrets.

## Database And Migrations

SQLite is used for development and tests. The database path is resolved to an absolute path at startup. The data directory is created when missing.

Explicit CLI commands:

```bash
polyglav-hub db upgrade
polyglav-hub db status
```

`db upgrade` applies pending forward-only migrations and prints each applied version. `db status` prints applied, pending, and mismatched migrations. A checksum mismatch stops migration and requires investigation. Never edit an applied migration; add a new forward-only migration.

Runtime database pragmas enable foreign keys, WAL journal mode, normal synchronous mode, busy timeout, and trusted schema off. Transactions use `BEGIN IMMEDIATE` for writes. Keep transactions short. Do not run multiple writers against one SQLite file and do not treat SQLite as a multi-node production database.

## Packages And Updates

Reusable modules and product apps are independently versioned packages. Bundled and externally installed Python packages use the same manifest and dependency contract.

- Operators install trusted packages through deployment or package tooling, never through browser uploads.
- Discovery uses installed Python distribution metadata. Explicit local package directories exist only for development.
- Before updating a module or package, inspect its dependents, their required version constraints, and its migrations.
- An update that violates an installed app or module constraint is blocked with a diagnostic. Do not force an update around a dependency constraint.
- Synchronize the catalog and apply package migrations with `polyglav-hub packages sync`. The command prints package keys and, when migrations were applied, a separate applied package migrations section. Incompatible updates to existing dependents are blocked with structured diagnostics before catalog changes are stored.
- App package views are read-only. Enable, disable, and update operations happen at hub level.

## Running The Server

Development:

```bash
polyglav-hub db upgrade
polyglav-hub serve --host 127.0.0.1 --port 8080
```

Production with WSGI:

```bash
polyglav-hub db upgrade
gunicorn --bind 0.0.0.0:8080 --workers 1 --threads 8 polyglav_hub.wsgi:app
```

The health endpoint is `/healthz`. The readiness endpoint `/readyz` reports whether the database exists and migrations are current. Both set no-store caching.

Request logs include timestamp, level, logger name, request id, and message. Clients can send a safe `X-Request-ID` matching letters, digits, dot, underscore, or dash up to 128 characters and receive it back on responses.

## Docker

Build:

```bash
docker build -t polyglav-hub .
```

Run:

```bash
docker run -d --name polyglav-hub \
  -p 127.0.0.1:8080:8080 \
  -e POLYGLAV_HUB_SECRET_KEY=change-me \
  -v "$PWD/data:/data" \
  polyglav-hub
```

The image runs as a non-root user, stores data under `/data`, applies migrations on startup through the entrypoint, and runs gunicorn with one worker and threads. The container exposes port 8080 and defines a health check against `/healthz`. Compose example is in `docker-compose.yml.example`.

## Reverse Proxy

The hub binds loopback by default. A reverse proxy is the intended network entry point.

- Proxy to `127.0.0.1:8080` and keep the bind host unchanged.
- Raise `client_max_body_size` above the configured maximum upload size so uploads and future archive imports are not rejected.
- Raise `proxy_read_timeout` for long agent turns and disable buffering for event streams.
- Overwrite `X-Forwarded-For` with the client address. Do not append untrusted client-supplied values when the hub trusts the first entry.
- Keep the hub port closed in the firewall and expose only the proxy port.
- Set `BASE_URL` to the public address used in invitation links.
- Set `SESSION_COOKIE_SECURE` and `PREFER_SECURE_URLS` once the proxy terminates TLS.
- Set `TRUST_PROXY_HEADERS=true` only when a trusted proxy is in front of the hub.

Example nginx server block:

```nginx
server {
    listen 80;
    server_name hub.example.com;

    client_max_body_size 512m;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;

        proxy_connect_timeout 10s;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_buffering off;
        proxy_request_buffering off;
    }
}
```

Validate and reload:

```bash
sudo nginx -t
sudo systemctl reload nginx
```

## Security

- Keep secrets in configuration or environment, never in the database or committed files.
- Keep app-scoped credential files mode 0600 outside the database and exports.
- Serve production traffic over HTTPS behind a reverse proxy and enable secure cookies and HSTS.
- Keep CSP, frame denial, referrer policy, and permissions policy active.
- Rate limit authentication and agent chat endpoints.
- Validate uploads, paths, sizes, and content types.
- Escape all user content and render agent Markdown through a safe subset.
- Test tenant isolation for every resource.
- Audit admin and security-sensitive actions.
- Treat installed package code as trusted. Do not allow browser uploads of executable packages.
- Never display deployment secrets on settings screens or return them in APIs.
- Do not log prompt content, tokens, or secrets in request logs.

## Logging And Monitoring

Application logs go to standard error with a consistent format and request id filter. Container deployments collect stderr. Health probes:

- `/healthz` checks process liveness and version.
- `/readyz` checks database presence and migration readiness.

Monitor readiness failures for missing database or pending migrations after deployment. Correlate client-reported errors with `X-Request-ID` and `meta.request_id`.

## Projects acceptance evidence

The Projects app acceptance pass covers project access isolation, task hierarchy and progress calculations, task-block lookup and synchronization, protocol pages, documents and notes, calendar aggregation, comments and files targets, search indexing, notifications, trash handling, archive remapping, agent tools, custom fields through managed database schemas, and the demo route. Targeted Projects and Databases tests pass on 2026-12-26.

## Testing And Acceptance

Local verification:

```bash
pytest -q
ruff check src tests scripts
python -m compileall -q src scripts
mypy src/polyglav_hub/auth.py src/polyglav_hub/config.py src/polyglav_hub/csrf.py src/polyglav_hub/db.py src/polyglav_hub/errors.py src/polyglav_hub/i18n.py src/polyglav_hub/middleware.py src/polyglav_hub/migrations.py src/polyglav_hub/security.py
coverage run -m pytest -q
coverage report
python scripts/smoke.py
```

CI runs the test suite on Python 3.11 through 3.14, separate lint, type, coverage, package, smoke, and Docker checks. The `dev` extra includes pytest, ruff, mypy, and coverage. The build check builds the wheel and source distribution, validates metadata, and confirms package data is present in the wheel.

The smoke script uses a temporary data directory, applies migrations through the CLI, starts a real server on a free loopback port, and checks health, readiness, and the API envelope. It does not use a real provider network.

Acceptance evidence for a work package records the exact commands run and outcomes in the final work commit. Release evidence covers full pytest, ruff, compileall, smoke, container checks where available, and documentation matching code.

v0.11.0 acceptance evidence (2026-12-20):

- `pytest -q`: `265 passed in 328.06s (0:05:28)`.
- `ruff check src tests scripts`: all checks passed.
- `python -m compileall -q src scripts`: passed.
- `python scripts/smoke.py`: passed all checks through logout.

v0.12.0 acceptance evidence (2026-12-21):

- `pytest -q`: `287 passed in 386.98s (0:06:26)`.
- `ruff check src tests scripts`: all checks passed.
- `python -m compileall -q src scripts`: passed.
- `python scripts/smoke.py`: passed all checks through logout.

## Backup And Recovery

For SQLite development or single-node use:

1. Stop the service or use SQLite backup tooling that accounts for WAL state.
2. Copy the database file together with any WAL and shared-memory files when copying live, or run a checkpoint and copy a consistent snapshot.
3. Copy the data directory containing uploads and future app secret directories according to backup policy. Secrets are backed up separately and excluded from app exports.
4. Verify restoration into a temporary directory and run `polyglav-hub db status` before returning to service.

App-level export and import exclude secrets, sessions, tokens, and notifications.

## PostgreSQL Path

The storage boundary keeps domain code independent of SQLite specifics where practical. A PostgreSQL path requires:

- A PostgreSQL migration track for kernel and package migrations.
- A PostgreSQL connection and transaction implementation behind the storage boundary.
- A PostgreSQL search backend replacing FTS5 behind the search interface.
- A job and event runner for agent turns replacing in-process execution.
- Deployment configuration for pooled connections.
- Integration tests against PostgreSQL before documenting it as supported.

## Troubleshooting

| Symptom | Check |
|---|---|
| Process exits during startup with file not found for config | `POLYGLAV_HUB_CONFIG` or `--config` path and file existence |
| Readiness returns not_ready database_missing | `DATA_DIR` and `DATABASE` paths and volume mounts |
| Readiness returns pending migrations | Run `polyglav-hub db upgrade` with the same configuration |
| Migration checksum mismatch | Do not edit applied migrations. Add a new forward-only migration and investigate local drift |
| Invalid boolean configuration error | Environment variable spelling and allowed true or false values |
| Unreachable from another machine | Hub binds loopback. Configure a reverse proxy and firewall rather than exposing port 8080 |
| Upload or archive rejected with 413 | Proxy `client_max_body_size` and configured upload limits |
| Streaming absent | Select embedded runtime where available and check proxy buffering for event streams |
| Stale theme or missing assets | Static asset paths and CSP headers allow same-origin assets |
| CSRF errors on writes | Send the session cookie and matching CSRF token, and verify proxy preserves headers and host |


Pages app coverage exercises the complete product flow: nested tree, shared blocks, links, file/image uploads, page and block comments with notifications, history restore, subtree trash restore, search, trusted tool context, archive export/import remapping, uninstall cleanup, and rendered accessibility states.


Databases module and app coverage exercises typed fields, relations, cross-app page references with both-app access checks, all five view types, filters and sorting, CSV, comments, revisions, database and record trash, search, tools, archive remapping, uninstall cleanup, and rendered accessibility states. Real-server smoke verifies the full Databases product flow.

# Install

This guide covers installation, configuration, and deployment. See the [documentation site](https://polyglav.github.io/polyglav-hub/) for the overview and reference docs.

## Requirements

- Python 3.11 or newer.
- SQLite through the Python standard library for development and tests.
- Optional: a Polyglav runtime environment for agent features (see [Polyglav integration](https://github.com/polyglav/polyglav-hub/blob/main/docs/polyglav.md)).

## Install From PyPI

```bash
pipx install "polyglav-hub[server]"
polyglav-hub db upgrade
polyglav-hub packages sync
polyglav-hub serve --host 127.0.0.1 --port 8080
```

Add the embedded agent runtime with the optional extra:

```bash
pipx install "polyglav-hub[server,agent]"
```

Profile settings and secret storage work without the `agent` extra. The embedded runtime requires it.

## Local Install

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Install the optional agent extra and server extra where needed:

```bash
pip install -e ".[server,agent]"
```

The `dev` extra installs pytest, ruff, mypy, and coverage. The `server` extra installs gunicorn. The optional `agent` extra installs Polyglav 0.60 for the embedded agent runtime.

## Configure

Copy the example configuration:

```bash
cp config.example.toml config.toml
```

`config.toml` is ignored by git. Edit values:

```toml
base_url = "http://127.0.0.1:8080"
host = "127.0.0.1"
port = 8080
allow_registration = true
trust_proxy_headers = false
session_cookie_secure = false
prefer_secure_urls = false
```

Generate and set a long random `secret_key` for any shared deployment. Environment variables prefixed `POLYGLAV_HUB_` override the file, for example `POLYGLAV_HUB_SECRET_KEY` or `POLYGLAV_HUB_PORT`.

Set `data_dir` or `database` to place data outside the repository. Defaults are `data` and `data/hub.sqlite3`.

## Migrate And Run

Apply kernel migrations:

```bash
polyglav-hub db upgrade
polyglav-hub db status
polyglav-hub packages sync
```

Run the development server:

```bash
polyglav-hub serve --host 127.0.0.1 --port 8080
```

Check health:

```bash
curl http://127.0.0.1:8080/healthz
curl http://127.0.0.1:8080/readyz
```

The hub includes RBAC roles and user management, install permission and visibility controls, the Chat module with embedded Polyglav runtime and scoped assistant, and the installable Polyglav app. The first registered account receives the administrator hub role, so disable open registration once initial accounts exist.

## Optional Polyglav Setup

Install the agent extra with `pip install -e ".[agent]"` and refresh package discovery with `polyglav-hub packages sync`. Profile settings and secret storage work without the agent extra; the embedded runtime requires it. Install the Polyglav app from the catalog with an account that has the hub app install permission. Provider credentials are stored in app-scoped 0600 files outside the database and exports. The default agent profile uses read mode and disables host filesystem, shell, git, edit, and development tools. See [Polyglav integration](https://github.com/polyglav/polyglav-hub/blob/main/docs/polyglav.md) for runtime configuration, assistant scopes, and upstream boundaries.

## Docker

Build the image:

```bash
docker build -t polyglav-hub .
```

Run with a persistent data volume:

```bash
docker run -d --name polyglav-hub \
  -p 127.0.0.1:8080:8080 \
  -e POLYGLAV_HUB_SECRET_KEY=change-me \
  -v "$PWD/data:/data" \
  polyglav-hub
```

The entrypoint runs database migrations and starts gunicorn with one worker and threads. The container stores data under `/data` and runs as a non-root user.

A compose example is available at `docker-compose.yml.example`. Adjust secrets and volumes before use.

## Reverse Proxy

The hub binds `127.0.0.1:8080` by default. Keep it loopback-only and proxy public traffic through nginx or another reverse proxy. The example server block in [Operations](https://github.com/polyglav/polyglav-hub/blob/main/docs/operations.md) proxies to the hub, raises upload body size, disables buffering for event streams, provides long turn timeouts, and forwards client address and scheme headers.

Set `base_url` to the public address so generated links resolve. Set `trust_proxy_headers = true` only behind a trusted proxy. Enable `session_cookie_secure` and `prefer_secure_urls` when the proxy terminates TLS.

## Verify

```bash
pytest -q
ruff check src tests scripts
python -m compileall -q src scripts
mypy src/polyglav_hub/auth.py src/polyglav_hub/config.py src/polyglav_hub/csrf.py src/polyglav_hub/db.py src/polyglav_hub/errors.py src/polyglav_hub/i18n.py src/polyglav_hub/middleware.py src/polyglav_hub/migrations.py src/polyglav_hub/security.py
coverage run -m pytest -q
coverage report
python scripts/smoke.py
```

CI runs the test matrix on Python 3.11 through 3.14 plus lint, type, coverage, package, smoke, and Docker checks. The smoke script starts a real server on a free loopback port with a temporary database, checks health, readiness, and API metadata, and stops the server.


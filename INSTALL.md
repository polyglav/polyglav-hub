# Install

## Requirements

- Python 3.11 or newer.
- SQLite through the Python standard library for development and tests.
- Optional: a Polyglav runtime environment for agent features (see `docs/polyglav.md`).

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

The `dev` extra installs pytest and ruff. The `server` extra installs gunicorn. The optional `agent` extra installs Polyglav for embedded agent runtime support in later work packages.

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

The v0.10.0 work line builds on v0.9.0, which includes the v0.7.0 Pages app plus the bundled Databases module with typed attributes, relations, cross-app page references, table/board/calendar/gallery/list views, filters, sorting, CSV, comments, history, trash, search, tools, and portability, and the installable Databases product app with its designer, record modes, comments, history, CSV, and archive support. v0.10.0 updates shell navigation, app landings, dashboard widgets, database archive actions, and client localization. Chat and the Polyglav app arrive in later work packages. The first registered account becomes the instance administrator, so disable open registration once initial accounts exist.

## Optional Polyglav Setup

Agent integration arrives with the chat and assistant module and Polyglav app work packages. Keep provider credentials in app-scoped 0600 files outside the database and exports. The default agent profile uses read mode and disables host filesystem, shell, git, edit, and development tools. See `docs/polyglav.md` for integration modes, configuration, and known upstream gaps kept locally in `.polyglav/gaps.md`.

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

The hub binds `127.0.0.1:8080` by default. Keep it loopback-only and proxy public traffic through nginx or another reverse proxy. The example server block in `docs/operations.md` proxies to the hub, raises upload body size, disables buffering for event streams, provides long turn timeouts, and forwards client address and scheme headers.

Set `base_url` to the public address so generated links resolve. Set `trust_proxy_headers = true` only behind a trusted proxy. Enable `session_cookie_secure` and `prefer_secure_urls` when the proxy terminates TLS.

## Verify

```bash
pytest -q
ruff check src tests scripts
python -m compileall -q src scripts
python scripts/smoke.py
```

The smoke script starts a real server on a free loopback port with a temporary database, checks health, readiness, and API metadata, and stops the server.


## Polyglav Agent Runtime

Install the agent extra with `pip install -e ".[agent]"`. The embedded runtime requires `polyglav>=0.60,<1`. Provider credentials are stored in private files under the data directory and are never included in exports. Configure provider, model, and permissions in the Polyglav app settings after installing the Chat module and Polyglav app packages.

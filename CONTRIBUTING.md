# Contributing

Thanks for contributing to Polyglav Hub.

## Getting started

```bash
git clone https://github.com/polyglav/polyglav-hub.git && cd polyglav-hub
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Hub targets Python 3.11 or newer and uses Flask, Jinja, and direct DB-API access. The stack has no build step, no npm, no ORM, and no CDN assets.

The optional `agent` extra installs Polyglav for the embedded agent runtime:

```bash
pip install -e ".[dev,agent]"
```

Profile settings and secret storage work without the `agent` extra. The embedded runtime requires it.

## Running checks

```bash
pytest -q
ruff check src tests scripts
python -m compileall -q src scripts
mypy src/polyglav_hub/auth.py src/polyglav_hub/config.py src/polyglav_hub/csrf.py src/polyglav_hub/db.py src/polyglav_hub/errors.py src/polyglav_hub/i18n.py src/polyglav_hub/middleware.py src/polyglav_hub/migrations.py src/polyglav_hub/security.py
coverage run -m pytest -q
coverage report
python scripts/smoke.py
```

Run the tests for the affected feature while iterating. Run the full suite and the real-server smoke script before closing a work package. Tests are deterministic and isolated with temporary data directories and databases; no real provider network is used.

## Project layout

See [AGENTS.md](AGENTS.md) for the architecture map, platform rules, data rules, UI rules, API rules, versioning, and commit conventions. The documentation set is described in [README.md](README.md).

## Pull requests

- Keep changes focused, with one logical change per pull request.
- Add or update tests for behavior changes.
- Update affected documentation in the same commit as the code.
- Add a changelog entry for every code or behavior change. Documentation-only changes do not need a changelog entry.
- Keep the stack plain: Jinja server-rendered screens, vanilla ES modules, plain CSS tokens, forward-only SQL migrations, and no build step.
- Follow the commit message rules in [AGENTS.md](AGENTS.md). Never push another contributor's branch.

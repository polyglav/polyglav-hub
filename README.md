# Polyglav Hub

<p align="center"><img src="https://raw.githubusercontent.com/polyglav/polyglav-hub/main/polyglav-hub.svg" alt="Polyglav Hub with the Polyglav app open" width="800"></p>

**Your apps. Your agent. Your hub.**

<p>
  <a href="https://pypi.org/project/polyglav-hub/"><img src="https://img.shields.io/pypi/v/polyglav-hub" alt="PyPI version"></a>
  <a href="https://polyglav.github.io/polyglav-hub/"><img src="https://img.shields.io/badge/docs-site-blue" alt="Documentation site"></a>
  <img src="https://img.shields.io/badge/python-%3E%3D3.11-blue" alt="Python >=3.11">
  <img src="https://img.shields.io/github/actions/workflow/status/polyglav/polyglav-hub/ci.yml?branch=main" alt="CI">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
</p>

Polyglav Hub is a self-hosted, app-agnostic application platform with Polyglav as its central agent runtime. It gives a small team identity, access control, shared services, a consistent monochrome interface, and a central agent runtime that works across installed apps.

The kernel owns identity, apps, membership, invitations, RBAC, settings, registries, notifications, search, files, comments, revisions, trash, audit, the API, and the UI shell. Shared capabilities live in modules. Domain products are installed as apps that depend on modules. An app instance is the workspace and the tenancy unit.

## Why Polyglav Hub

- **App platform, not a suite of silos** - install product apps into one hub with shared identity, memberships, permissions, comments, files, search, revisions, trash, and notifications.
- **Modules are shared capabilities** - Blocks, Pages, Databases, and Chat own reusable data, services, and UI primitives. Apps declare module dependencies instead of reimplementing shared capabilities.
- **Apps are explicit products** - users install apps from the catalog or restore them from archives. App names, slugs, navigation, settings, and dependencies come from package definitions.
- **Polyglav is central** - the Chat module embeds Polyglav with streaming events, permission prompts, tool bridging, app-scoped profiles and secrets, sessions, and app, global, and web-only assistant scopes.
- **Monochrome and fast** - server-rendered Jinja, vanilla ES modules, plain CSS design tokens, no build step, no CDN assets, and light and dark themes.
- **Local-first and portable** - explicit app tables, JSON documents with schema metadata, app-scoped archives, forward-only migrations, and trusted packages installed by deployment or CLI.
- **Ready for a small team** - hub roles and user management, app visibility controls, invitations, access requests, and an audit trail without seeding demo content.

## What you can do with it

- **Write and organize** in the installable Pages app with nested pages, page kinds, links, backlinks, comments, history, and the shared drag-and-drop block editor.
- **Model structured work** in the Databases app with typed fields, relations, page references, table, board, calendar, gallery, and list views, filters, sorting, CSV export, comments, history, and trash.
- **Work with the agent** in the installable Polyglav app with full-page chat, sessions, export, settings, model discovery, streaming output, thinking, tool activity, and permission prompts.
- **Get contextual help** from the floating assistant on hub and app pages, scoped to the current app, all accessible apps, or the web only.
- **Invite a team** with hub roles, per-app memberships, invitations, access requests, per-user app visibility, and soft deletion.
- **Move data** with app archive export and import that exclude secrets and sessions, plus safe uninstall cleanup.

## How it works

1. **Start a hub** - run the server locally, with gunicorn, or in Docker with persistent data.
2. **Create an account** - the first registered account receives administrator access; open registration can be disabled afterward.
3. **Install product apps** - sync the package catalog and install Pages, Databases, and Polyglav for your team.
4. **Invite people and assign roles** - use hub roles and app memberships to control what each person can access.
5. **Add the agent** - install the optional Polyglav extra and configure provider credentials in the app-scoped settings screen.

## Install

With pipx:

```bash
pipx install "polyglav-hub[server]"
polyglav-hub db upgrade
polyglav-hub packages sync
polyglav-hub serve --host 127.0.0.1 --port 8080
```

Add the embedded agent runtime with the `agent` extra:

```bash
pipx install "polyglav-hub[server,agent]"
```

Profile settings and secret storage work without the `agent` extra. The embedded runtime requires it.

From source:

```bash
git clone https://github.com/polyglav/polyglav-hub.git
cd polyglav-hub
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[server,agent]"
polyglav-hub db upgrade
polyglav-hub packages sync
polyglav-hub serve --host 127.0.0.1 --port 8080
```

With Docker:

```bash
docker build -t polyglav-hub .
docker run -d --name polyglav-hub \
  -p 127.0.0.1:8080:8080 \
  -e POLYGLAV_HUB_SECRET_KEY=change-me \
  -v "$PWD/data:/data" \
  polyglav-hub
```

See [INSTALL.md](https://github.com/polyglav/polyglav-hub/blob/main/INSTALL.md) for configuration, reverse proxy setup, and verification commands.

## Learn more

- [Documentation site](https://polyglav.github.io/polyglav-hub/) - overview, guides, and reference docs.
- [AGENTS.md](https://github.com/polyglav/polyglav-hub/blob/main/AGENTS.md) - architecture and conventions.
- [CONTRIBUTING.md](https://github.com/polyglav/polyglav-hub/blob/main/CONTRIBUTING.md) - development workflow and checks.
- [SECURITY.md](https://github.com/polyglav/polyglav-hub/blob/main/SECURITY.md) - vulnerability reporting and deployment security.
- [VISION.md](https://github.com/polyglav/polyglav-hub/blob/main/VISION.md) - product direction and future apps.
- [PLAN.md](https://github.com/polyglav/polyglav-hub/blob/main/PLAN.md) - ordered work packages.
- [CHANGELOG.md](https://github.com/polyglav/polyglav-hub/blob/main/CHANGELOG.md) - version history.

## License

MIT. See [LICENSE](https://github.com/polyglav/polyglav-hub/blob/main/LICENSE).

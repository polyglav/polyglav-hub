# Polyglav Hub

**Your apps. Your agent. Your hub.**

<img src="polyglav-hub.svg" alt="Polyglav Hub with the Polyglav app open" width="800">

Current version: **v0.13.0** (Python >= 3.11, MIT, Flask)

Polyglav Hub is a self-hosted, app-agnostic application platform with [Polyglav](https://polyglav.github.io/polyglav/) as its central agent runtime. It gives a small team identity, access control, shared services, a consistent monochrome interface, and a central agent runtime that works across installed apps.

The kernel owns accounts, sessions, API tokens, hub roles and permissions, invitations, access requests, settings, the app and module catalogs, audit, the API, and the UI shell. Shared capabilities are modules. Domain products are installable apps that depend on modules. An app instance is the team workspace and the tenancy unit.

## Why Polyglav Hub

- **App platform, not a suite of silos** - install product apps into one hub with shared identity, memberships, permissions, comments, files, search, revisions, trash, and notifications.
- **Modules are shared capabilities** - Blocks, Pages, Databases, and Chat own reusable data, services, and UI primitives. Apps declare module dependencies instead of implementing shared capabilities again.
- **Apps are explicit products** - users install apps from the catalog or restore them from archives. App names, slugs, navigation, settings, and dependencies come from package definitions.
- **Polyglav is central** - the Chat module embeds Polyglav with streaming events, permission prompts, tool bridging, app-scoped profiles and secrets, and app, global, and web-only assistant scopes.
- **Monochrome and fast** - server-rendered Jinja, vanilla ES modules, plain CSS design tokens, no build step, no CDN assets, and light and dark themes.
- **Local-first and portable** - explicit app tables, JSON documents with schema metadata, app-scoped archives, forward-only migrations, and trusted packages installed by deployment or CLI.
- **Ready for a small team** - hub roles and user management, app visibility controls, invitations, access requests, and an audit trail without seeding demo content.

## What you can do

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

## Current state

- **Kernel** - identity, sessions, CSRF protection, API tokens, hub RBAC roles and permissions, user management, invitations, access requests, instance settings, audit logging, notifications, comments, files, search, revisions, trash, export and import, and the extension runtime.
- **Modules** - Blocks with shared content tables and the drag-and-drop editor, Pages with trees, kinds, links, and backlinks, Databases with typed fields, relations, views, queries, CSV, and search, and Chat with the embedded Polyglav runtime adapter, events, permission broker, and tool bridge.
- **Apps** - Pages, Databases, and Polyglav product apps with sidebars, screens, settings, archives, and uninstall hooks.
- **API and UI** - versioned `/api/v1` envelopes, bearer tokens for automation, monochrome shell, floating assistant, accessible controls, and light and dark themes.

See the [Changelog](changelog.md) for the complete history and the [Architecture](reference/architecture.md) and [Modules](reference/modules.md) reference docs for contracts.

## Getting started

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

Profile settings and secret storage work without the Polyglav extra. Install `.[agent]` to enable the embedded agent runtime. See the [Install guide](install.md) and [Polyglav integration](reference/polyglav.md) for configuration, reverse proxy, and runtime setup.

## Development

- [Roadmap](roadmap.md) - ordered work packages.
- [Backlog](backlog.md) - open atomic tasks.
- [Vision](vision.md) - product direction and future apps.
- [Changelog](changelog.md) - version history.
- [Operations](reference/operations.md) - deployment, security, testing, and troubleshooting.
- [API](reference/api.md) - envelopes, authentication, errors, and endpoints.
- [UI](reference/ui.md) - design system, shell, screens, and accessibility.

## License

Polyglav Hub is MIT licensed. See the `LICENSE` file in the repository.

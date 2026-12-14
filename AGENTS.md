# Polyglav Hub Agent Guide

Read this file fully at the start of every session. Then check `PLAN.md` and `TODO.md`.

## Project

Polyglav Hub is a self-hosted, app-agnostic application platform with Polyglav as its central agent runtime. The kernel provides identity, apps, membership, invitations, RBAC, settings, registries, files, notifications, search, comments, revisions, trash, audit, an API, and a monochrome UI shell.

Shared capabilities are modules. Domain products are apps that depend on modules. Packages are independently versioned trusted deployable bundles. Reusable modules and product apps use separate package boundaries. An app instance is a workspace and tenancy unit. There are no nested workspaces inside apps.

Users install product apps from the catalog or restore them from archives. Users never create blank apps or choose module combinations. Each app definition has at most one installed instance in a hub. App names and slugs come from the definition.

Blocks are a shared module with generic tables, services, and reusable drag-and-drop editor UI. Any app that needs block content depends on Blocks and must not implement its own editor.

Polyglav is the central product app. Future apps are documented in `VISION.md`; they do not add kernel branches.

## Hard Constraints

- Python 3.11 or newer.
- Flask, Jinja, and direct DB-API access.
- No SQLAlchemy, no ORM, no WTForms.
- No npm, no build step, no CDN assets.
- Vanilla ES modules and plain CSS with design tokens.
- Monochrome UI, light and dark themes, inline SVG icons.
- UUIDv4 identifiers for domain records.
- UTC ISO-8601 timestamps.
- `/api/v1` with a `{data, meta}` success envelope and a structured error envelope.
- Forward-only SQL migrations. No destructive schema changes.
- Every tenant record carries `app_id`.
- Every module or app-owned record carries `app_key` where the table is shared across apps.
- App is the workspace. Do not add nested workspace tables, switchers, or scoping.
- Modules are hub capabilities that apps depend on. Never configure a module differently per app.
- JSON documents plus schema metadata. No EAV core.
- pytest plus a real-server smoke script.
- Docker and CI.
- MIT license.
- English UI with centralized strings.
- Practical WCAG AA.
- No seeded demo content.

## Commands

Target commands:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

polyglav-hub db upgrade
polyglav-hub db status
polyglav-hub serve --host 127.0.0.1 --port 8080
polyglav-hub packages sync
polyglav-hub search reindex [--app APP_ID]
polyglav-hub trash purge --app APP_ID --yes
polyglav-hub export --app APP_ID --out ARCHIVE.zip
polyglav-hub import ARCHIVE.zip --owner USER_EMAIL

pytest tests/path_to_feature
pytest -q
ruff check src tests scripts
python -m compileall -q src scripts
python scripts/smoke.py
```

Commands for search, trash, export, and import arrive with their work packages. Do not document commands before they exist.

Testing policy:

- Per commit, run only the tests for the affected feature.
- When a work package is finished, run the full suite.
- Run the real-server smoke script before closing a work package.
- Keep tests deterministic and isolated with temporary data directories and databases.

## Architecture Map

- `src/polyglav_hub/`: kernel package.
- `src/polyglav_hub/app.py`: Flask application factory.
- `src/polyglav_hub/config.py`: defaults, TOML, environment.
- `src/polyglav_hub/db.py`: DB-API boundary, transactions, row mapping.
- `src/polyglav_hub/migrations/`: forward-only SQL migrations.
- `src/polyglav_hub/migrations.py`: migration discovery, checksums, status, and apply.
- `src/polyglav_hub/domain/`: future kernel domain services.
- `src/polyglav_hub/api/`: `/api/v1` resources and response envelopes.
- `src/polyglav_hub/web/`: server-rendered routes.
- `src/polyglav_hub/templates/`: Jinja shell and components.
- `src/polyglav_hub/static/`: CSS tokens and ES modules.
- `packages/` or installed Python distributions: independently versioned packages providing modules or app definitions with migrations, templates, and static assets.
- `demo/index.html`: self-contained product demo with simulated data, never production seed content.
- `tests/`: pytest suite and real-server smoke support.
- `docs/`: focused architecture, module, UI, API, Polyglav, and operations documents.

The kernel owns identity, tenancy, RBAC, settings, the app and module registries, the agent runtime bridge, audit, and the UI shell. Modules own reusable capabilities and their extension points. Apps own domain data and UI. Apps call kernel and module services instead of reimplementing them.

## Platform Rules

- Packages are trusted Python code installed by deployment or CLI, never uploaded from the browser.
- Package manifests declare modules or app definitions, package and component versions, API version, kernel compatibility, entry points, migrations, permissions, navigation, settings, comment targets, search indexers, revision handlers, trash handlers, export hooks, tools, and widgets.
- Reusable modules and product apps stay in separate packages. Package manifests declare every dependency with a version constraint.
- The catalog records installed versions, package sources, dependency edges, and reverse dependents. Update checks must report incompatible dependents before changing a module version.
- Bundled and externally installed Python distributions use the same discovery contract through installed distribution metadata. Local package paths are explicit development overrides only.
- Modules are enabled for the hub. App definitions declare `depends_on` module requirements with version constraints.
- Installing or enabling an app validates that required modules are available and compatible. Report clear diagnostics when dependencies are missing.
- Installing an app happens only from its package definition, and each definition has at most one installed instance. There is no blank app creation path.
- App names and slugs come from definitions. App settings are declared by the definition. Never configure a module or dependency set per app.
- Disabling a module or app hides routes and navigation and never deletes data.
- Module and app migrations are namespaced and forward-only.
- UI routes live under predictable app prefixes. API routes live under `/api/v1` with app-scoped prefixes for app-owned resources.
- App secrets are stored in 0600 files and are never returned by the API or included in exports.
- Packages and apps register comment targets, search indexers, revision handlers, trash handlers, export hooks, UI slots, home widgets, settings panels, and agent tools through kernel interfaces.
- Tool handlers receive kernel-supplied app, user, permissions, and request id. Never trust model-provided app or user identifiers.

## Data Rules

- Use UUIDv4 for domain identifiers.
- Store timestamps as UTC ISO-8601 text.
- Store JSON documents as text. Parse and validate in Python.
- Use explicit tables for app data. Do not create generic entity, attribute, value tables.
- Use relation join tables when relations are needed.
- Use soft delete with `deleted_at` and `deleted_by`.
- Add indexes for app scoping, foreign keys, and frequent lookups.
- Keep migrations additive. Add columns and tables instead of rewriting or dropping.
- Keep SQLite simple. It is a development and test backend.
- Keep SQL portable where practical. Put FTS5 behind a search interface.
- Do not build a database-backed job queue or polling lock table.

## Polyglav Rules

- Polyglav is a core integration.
- Embedded runtime is the default and the acceptance path.
- HTTP mode is a reduced fallback with no streaming, interactive prompts, or tool bridge.
- Keep the embedded adapter isolated and pin a tested Polyglav version.
- Use a custom UI sink for tokens, thinking, tools, status, footer, and errors.
- Use a pending permission broker for browser confirmation.
- Use a cancellation token around the provider stream.
- Use app-scoped Polyglav configuration, roles, teams, and session directories.
- Enable roles, teams, and skills for handoffs. Use `sub_ui` to stream sub-agent events.
- Keep `handoff_permission` and `catalog_permission` conservative by default.
- Disable host filesystem, shell, git, edit, and dev tools by default.
- Default to read mode.
- Keep provider credentials in a 0600 file outside the database and exports.
- Document integration and workarounds in `docs/polyglav.md`.
- Keep the upstream gap handoff local in `.polyglav/gaps.md`. It is ignored and never committed.

## Comment Rules

- Comments are a kernel service.
- A comment target is registered by an app or module with existence, permission, title, and URL hooks.
- Anchors are opaque JSON validated by the target.
- The generic comments panel works with every registered target and supports threads, replies, resolution, mentions, and file attachments through the files service.
- Mentions and replies create notifications.
- Authors edit their own comments. Admins can moderate.

## Notification Rules

- Notifications are an in-app inbox.
- Use the delivery interface for future SMTP or other channels.
- Do not send email in the current release.
- Notify mentions, replies, invite acceptance, app changes, and chat turn completion or failure.
- Deduplicate by actor, entity, and type within a short window.
- Never notify the author about their own action.
- Notifications are user and app scoped. Hub-wide pages can show all apps.

## UI Rules

- Monochrome palette with neutral surfaces, borders, and typography.
- One high-contrast accent derived from the foreground color.
- Semantic color only for destructive actions, errors, and status.
- System font stack.
- CSS custom properties for color, spacing, radius, typography, and z-index.
- Light and dark themes with a no-flash bootstrap.
- Server-rendered Jinja shell with ES module enhancement.
- App sidebars show app-specific navigation and content. Hub-level actions live in the shell header and user menu.
- Hub-level pages keep the app context empty and hide app switching.
- App Packages tabs are read-only dependency and health views. Package lifecycle and updates are hub-level operations.
- Reusable UI such as the block editor and drag-and-drop controls belongs to its module and is composed by apps.
- No inline event handlers.
- Centralized English strings used by Python and JavaScript.
- Skip link, landmarks, labeled forms, keyboard menus, focus traps, and live regions.
- Respect reduced motion.
- No seeded content. Use empty states. The static product demo is separate and never becomes production seed data.

## API Rules

- All JSON resources live under `/api/v1`.
- Success: `{"data": ..., "meta": {"request_id": "...", ...}}`.
- Error: `{"error": {"code": "...", "message": "...", "details": ...}, "meta": {"request_id": "..."}}`.
- Cookie auth uses CSRF for writes.
- Bearer tokens are for automation.
- Paginate list endpoints.
- Return consistent auth, permission, validation, conflict, rate limit, and upstream errors.
- Stream agent events with SSE.

## Security Rules

- Test tenant isolation for every resource.
- Escape all user content.
- Render agent Markdown through a safe subset.
- Validate uploads, paths, sizes, and content types.
- Use CSP, frame denial, referrer policy, and HSTS in production.
- Rate limit login and chat.
- Never send secrets to the browser.
- Audit admin and security-sensitive actions.
- Treat app code as trusted. Document the boundary.

## Versioning

- v0.1.0 is the platform foundation.
- Each work package uses one minor version starting at v0.2.0.
- The first commit of a version starts the CHANGELOG section without a date and bumps `pyproject.toml`.
- The last commit of a version adds the date to the CHANGELOG version line.
- The date rides in the final work commit. Do not add a standalone release or date commit.
- Do not reuse a published version.
- Packages are versioned independently of the hub. Their manifest versions and dependency constraints drive install and update checks.

## Commit Policy

- One line only.
- Start with a past-tense verb: Added, Changed, Fixed, Moved, Removed, Renamed, Updated.
- No conventional-commit prefixes, task numbers, phase labels, issue numbers, or emoji.
- No semicolons, em dashes, or en dashes.
- No trailing period.
- Keep the message short and terse.
- Commit each finished step without waiting for a separate request.
- Never push.
- Add a changelog entry for every code or behavior change in the same commit.
- Entries under each version form a single flat bullet list, newest first. Add a new entry at the top of the current version section.
- Documentation-only changes get no changelog entry. Do not record planning bookkeeping, acceptance evidence, or release logistics in `CHANGELOG.md`.
- Update affected documentation in the same commit as the code.
- Do not create a separate documentation commit for a code change.
- Separate documentation commits are allowed for new tasks and for dedicated documentation work.
- Record acceptance evidence in the final work commit. Do not add a release evidence commit.

## Documentation Policy

Keep the set small and current.

- `VISION.md`: product direction and future app sketches.
- `README.md`: what the hub is, status, quickstart, links.
- `INSTALL.md`: install, configuration, Polyglav setup, Docker, reverse proxy.
- `AGENTS.md`: this guide.
- `PLAN.md`: ordered work packages.
- `TODO.md`: atomic open tasks.
- `CHANGELOG.md`: flat version history, newest first, code and behavior changes only.
- `docs/architecture.md`: layers, tenancy, data model, extension runtime, tool bridge, comments, storage, future apps.
- `docs/modules.md`: module and app author contracts.
- `docs/api.md`: envelopes, auth, errors, endpoints.
- `docs/ui.md`: monochrome design, shell, components, screens, accessibility.
- `docs/polyglav.md`: integration, configuration, gaps, workarounds.
- `docs/operations.md`: operations, security, testing, acceptance, troubleshooting.

Do not add a document for every feature. Put details in the relevant document.

Finished work leaves `PLAN.md` and `TODO.md` and is described in `CHANGELOG.md`.

## Session Steps

1. Read this file fully.
2. Read `PLAN.md` for the next work package and `TODO.md` for atomic tasks.
3. Inspect the affected code and tests.
4. Run the smallest relevant tests before and after the change.
5. Update the changelog and affected docs in the same commit.
6. Run the full suite when the work package is finished.
7. Run the smoke script before closing the work package.

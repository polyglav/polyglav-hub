# Architecture

Status: platform architecture. v0.1.0 implements the foundation layer. v0.2.0 adds identity, sessions, CSRF, tokens, instance settings and administrators, installed apps, memberships, invitations, access requests, roles, permissions, audit, and isolation coverage. v0.3.0 adds extension manifests, distribution discovery, catalog storage, dependency diagnostics, package migrations, guarded routes, lifecycle safeguards, and runtime registries. v0.4.0 adds the server-rendered shell and administrative screens. v0.5.0 adds files, comments, notifications, search, revisions, trash, export/import, and uninstall cleanup. v0.6.0 adds Blocks and Pages modules. v0.7.0 adds the Pages app. v0.8.0 adds the Databases module. v0.9.0 adds the Databases app. v0.10.0 and v0.11.0 refine shell screens, database controls, revisions, notifications, and add the interactive product demo. v0.12.0 adds hub RBAC roles, permissions, user management, app install permission, per-user hide and manage actions, the Chat module with embedded Polyglav runtime, streaming events, permission broker, tool bridge, app-scoped profiles and secrets, assistant scopes, and the Polyglav app.

## Purpose

Polyglav Hub is a self-hosted, app-agnostic application platform. The kernel provides identity, installed apps, membership, invitations, request access, RBAC, settings, package and module registries, audit, an API, and a monochrome UI shell. Modules provide shared capabilities, tables, services, and UI primitives. Apps provide domain products and data. Polyglav is the central agent runtime.

Apps can be added as trusted packages without kernel branches. Apps depend on modules instead of reimplementing shared capabilities, and modules are never configured per app.

## Runtime Layers

```text
Browser
  Jinja server-rendered shell and ES modules
  /api/v1 and SSE
Flask application
  web routes
  api resources
  kernel services
  module services
  app services
  extension runtime
Storage boundary
  SQLite for development and test
  PostgreSQL path for production
External systems
  Polyglav providers
  optional web search endpoint
  future SMTP delivery
```

- `src/polyglav_hub/`: kernel Python package.
- `src/polyglav_hub/app.py`: Flask application factory.
- `src/polyglav_hub/config.py`: defaults, TOML, environment.
- `src/polyglav_hub/db.py`: DB-API boundary, transactions, row mapping.
- `src/polyglav_hub/migrations.py`: forward-only migration runner and status.
- `src/polyglav_hub/domain/`: kernel domain services.
- `src/polyglav_hub/api/`: JSON resources and envelopes.
- `src/polyglav_hub/web/`: server-rendered routes.
- `src/polyglav_hub/templates/`: Jinja shell and components.
- `src/polyglav_hub/static/`: design tokens, CSS, and ES modules.
- `src/polyglav_hub/extensions/`: package, module, and app registries and runtime.
- Installed Python distributions or `packages/`: trusted packages with manifests, modules, app definitions, migrations, templates, and static assets.
- `demo/index.html`: separate self-contained product demo with simulated data.

## Platform Model

| Concept | Responsibility |
|---|---|
| Kernel | Identity, installed apps, membership, invitations, request access, RBAC, settings, package and module registries, UI shell, API, audit, extension runtime, and agent runtime bridge |
| Package | Independently versioned trusted deployable bundle with manifest, entry, migrations, code, templates, static assets, and declared modules or app definitions |
| Module | Shared hub capability with a manifest, migrations, services, routes, tables, templates, reusable UI primitives, API, and tools |
| App definition | Installable product shape declared by a package with required modules, routes, navigation, permissions, settings, widgets, and tools |
| App instance | Installed app in a hub with slug, name, members, declared settings, sidebar, routes, and app-scoped data |

Rules:

- Packages are trusted code installed by deployment or command line. Browser uploads are never executed.
- Reusable modules and product apps have separate package boundaries. A package may declare a module or an app definition, not a user-composed combination.
- Package and component versions are independent of the hub version. Every dependency uses a version constraint.
- Bundled packages ship with the deployed application. External packages are installed as Python distributions. Both are discovered through installed distribution metadata or explicit entry points. Configured local directories are explicit development overrides.
- Modules are enabled for the hub. They declare versions, API compatibility, migrations, and contracts.
- App definitions declare versioned module dependencies with `depends_on`.
- Installing or enabling an app checks that required modules are enabled and compatible. Missing or incompatible dependencies block installation with clear diagnostics.
- Modules are not configured per app and cannot be swapped differently for one app instance.
- Users install apps from the catalog or restore them from archives. There is no blank app creation path.
- Each app definition has at most one installed instance in a hub.
- App names and slugs come from the definition. Eligible app settings are declared by the definition.
- Disabling an app or module hides routes and navigation and never deletes data. Installed app disablement preserves memberships, settings, dependencies, and module rows so it can be re-enabled. Per-user visibility hides app cards and direct use for that user.
- Archiving exports all app data. Export, import, and uninstall hooks are scoped to the app package and its module dependency closure. Import restores an app only when its definition is not installed and rejects conflicts without overwriting data. Cross-app page references are explicit `{app_id, page_id}` links and resolve only when the viewer can access both apps.
- Kernel services expose generic registries. Kernel code must not import app packages or contain app-specific branches.
- Module and app data carries `app_id`. Shared module tables are namespaced with their owning module or app key.
- Every app instance is a workspace and tenancy unit. There is no nested workspace concept.

## Package Dependencies And Updates

The extension runtime records packages, provided modules, app definitions, installed versions, package source, and dependency edges with constraints.

- A module package declares dependencies on other modules with version constraints.
- An app package declares direct module dependencies with version constraints.
- Transitive dependencies are resolved and displayed with their owning packages and versions.
- Reverse dependents are computed before any module update.
- An update that would violate an installed app or module constraint is blocked with a diagnostic naming the dependent, its constraint, and the available version.
- Module and app migrations run with the owning package version and remain forward-only.
- An app Packages tab is a read-only health and dependency view. Hub-level operations change package and module lifecycle.

## Shared Module Ownership

Shared tables and capabilities belong to modules, not to the first app that uses them.

- The Blocks package owns generic block tables, block types, ordering, validation, services, and the reusable drag-and-drop editor UI.
- The Pages package owns page trees, page kinds, links, and backlinks. It depends on Blocks version constraints and composes the Blocks editor instead of implementing another block model.
- The Pages app package owns product navigation and screens. It depends directly on the Pages and Blocks modules it consumes and loads their assets through app-scoped package routes.
- Future apps that need block content depend on Blocks directly and reuse its data and editor contracts.
- The Databases package owns schema definitions, typed records, relations, views, queries, exports, and associated handlers. The Databases app package owns product screens.
- The Projects app package owns explicit tables for projects, tasks, milestones, protocols, access grants, and the contact directory. Projects records remain queryable relational rows rather than generic database records.
- A module exposes read and write services for its tables. Apps call module services rather than duplicating module tables or UI behavior.

## Request Lifecycle

1. The request passes security headers and request id middleware.
2. Configuration and logging are active.
3. Authentication resolves a cookie session or bearer token.
4. App resolution resolves installed app context, membership, role, and visibility when the route is app-scoped.
5. The route or API handler validates input.
6. Kernel, module, and app services apply permissions and app filters.
7. Module APIs verify that the app declares the module dependency, and portability or cleanup hooks are limited to the app owning package and its module dependency closure.
8. The storage boundary opens a connection and runs a transaction when needed.
9. The response renders as HTML or a JSON envelope.
10. Audit, notification, revision, search, and trash hooks run when the action requires them.

## Tenancy And Identity

- Every tenant record carries `app_id`.
- Every app instance has a unique slug, name, app definition reference, description, join policy, lifecycle state, and declared settings. Name and slug are derived from the definition and cannot be changed by a free-form editor.
- Users register with email and password or accept an invite link.
- Installed apps have open, invite-only, or locked access. Open installed apps can be joined. Locked apps require an access request approved by an owner or administrator.
- Request access creates no membership until approval. Pending requests are visible only to authorized app administrators and the requester.
- Roles are owner, admin, member, and guest with a permission matrix per app. Owners have every permission including archive and uninstall controls. Admins manage app settings, members, invitations, access requests, export, and content but not removal. Members use the app and content and write comments. Guests read app content only.
- Hub administration uses hub roles separate from app roles. The built-in administrator role grants every hub permission, and the first registered user receives it. The users.is_admin field is kept synchronized as a compatibility flag.
- Editable instance settings are stored in `instance_settings` and override deployment configuration at request time. Secrets stay in deployment configuration and are never stored or shown by settings screens.
- Cookie sessions use HttpOnly, SameSite, Secure in production, CSRF tokens, and rate limits.
- API tokens support automation and carry scoped permissions.
- Passwords use a current password hash from Werkzeug.
- Audit logs cover login, membership, app, permission, export, admin, request access, and module schema changes.

A schema invariant test enumerates tenant tables and exceptions are explicit: global identity tables, app registry tables, migration tables, and global reference tables.

## Data Model

Kernel tables:

| Table | Purpose |
|---|---|
| `users` | Accounts, administrator compatibility flag, disabled state, and soft deletion |
| `instance_settings` | Runtime overrides for editable settings |
| `user_sessions` | Browser sessions |
| `api_tokens` | Automation tokens |
| `apps` | Installed app instances, definition key and installed version, join policy, and lifecycle state |
| `memberships` | User roles per app |
| `invitations` | Invite links, roles, expiry, and acceptance |
| `app_access_requests` | Pending requests for locked installed apps |
| `packages` | Package catalog with versions and installation source |
| `modules` | Module catalog discovered from package manifests |
| `app_definitions` | Installable app definitions declared by packages |
| `extension_dependencies` | Module, app-definition, and installed-app dependency constraints and reverse-dependency queries |
| `app_settings` | Declared per-app setting overrides |
| `app_visibility` | Per-user visibility overrides for installed apps |
| `dashboard_layouts` | User dashboard widget layout and spans |
| `hub_roles` | Hub roles and built-in administrator and member roles |
| `hub_role_permissions` | Hub role permission assignments |
| `user_hub_roles` | Hub role assignments per user |
| `chat_agent_profiles` | App-scoped agent configuration without secrets |
| `chat_sessions` | User-owned chat sessions with scope and app context |
| `chat_turns` | Persisted chat prompts, answers, tools, usage, cost, and status |
| `comments` | Generic comment rows with registered target type and id |
| `comment_attachments` | File references attached to comments |
| `notifications` | In-app inbox rows |
| `files` | File metadata and storage references |
| `revisions` | Generic snapshots for registered targets |
| `search_documents` | Search projection rows populated by indexers |
| `audit_log` | Security and admin audit |
| `schema_migrations` | Kernel migration state |
| `package_migrations` | Namespaced package, module, and app migration state |
| `system_metadata` | Kernel metadata key and value |

Module and app tables are registered through migrations in their packages. They use explicit tables or JSON documents with schema metadata. Relations use join tables. No universal entity, attribute, value core exists.

All app-owned rows carry `app_id`. Shared module tables carry `app_id` and `app_key` when multiple apps can store records in the same table. Child rows inherit scope through their parent. Soft deletion uses `deleted_at` and `deleted_by`. Project access is granted directly to users or through app teams and applies to project-scoped records only. Directory records remain reusable across projects. Task progress averages non-canceled leaf tasks. A leaf uses finished checklist blocks when block progress is enabled and falls back to finished status otherwise. Parent, milestone, and project progress use the same leaf values.

Cross-app references are explicit. They store the source app and target app. A reader must have access to both apps; otherwise the reference renders as unavailable without exposing target content. Exports preserve unresolved references only when the archive includes a mapping or reports them explicitly.

## Storage Boundary

SQLite is the development and test backend. It is not the production concurrency story.

- Use a small `Database` boundary for connections, transactions, parameters, and row mapping.
- Keep domain services free of SQLite-specific behavior.
- Use FTS5 behind a search backend interface.
- Keep migrations per dialect. Start with SQLite. Add PostgreSQL when needed.
- Use WAL, foreign keys, short transactions, and one writer in development.
- Do not build a database-backed job queue or polling lock table.
- Agent turns use an in-process executor and an in-memory event bus.
- A process restart marks running turns as interrupted.
- For production concurrency, use PostgreSQL and a real task runner.

The PostgreSQL path requires:

- A PostgreSQL migration track.
- A PostgreSQL search backend.
- A job and event runner for agent turns.
- Connection pooling and deployment configuration.

## Extension Runtime

Packages are discovered from installed distribution metadata during deployment or `polyglav-hub packages sync`. Explicit local directories may be configured for development. The registry validates manifests, checks kernel compatibility, records packages, modules, app definitions, dependencies, and applies namespaced migrations.

Registries exposed by the kernel:

- UI slots and template blocks for app navigation, sidebar content, app landing pages, settings tabs, home widgets, and shared UI primitives.
- Home widget providers with key, title, icon, description, span support, and context rendering.
- Settings panels for instance and app settings.
- Comment target handlers with existence, permission, title, URL, and anchor validation.
- Search indexers that project app content into `search_documents` and support scoped reindexing.
- Revision handlers for targets that need snapshots and restore.
- Trash handlers for soft-deleted entity types and restore or purge actions.
- Portability hooks for export and import snapshots with ID remapping and file hashing.
- Agent tools with schema metadata and handlers that receive kernel-supplied context.
- Notification delivery channels behind a common interface.
- Module UI components and editor primitives that apps compose through slots.

Detailed author contracts live in `docs/modules.md`.

## Agent Runtime

Polyglav is a core integration. The kernel owns app agent profiles, sessions, streaming events, permission prompts, cancellation, and the tool bridge.

- Embedded runtime is the default and acceptance path. It runs the Polyglav engine in process behind an isolated adapter.
- The Polyglav dependency is pinned to a tested 0.60 line. Its event schema v1, TurnHandle cancellation, permission broker, sessions, workspaces, providers, and workspace-scoped credentials are used through the isolated adapter. The remote HTTP path supports streaming turns, decisions, sessions, and provider configuration through the serve API. Hub and app tools over remote HTTP require an MCP bridge; embedded mode is the complete acceptance path.
- A custom UI sink converts runtime events into token, thinking, tool, status, footer, and error events.
- SSE streams events to the browser through the chat module.
- A pending permission broker holds write-class tool calls until the browser grants or denies them.
- A cancellation token wraps the provider stream so stopping a turn is immediate.
- Agent profiles reference providers, models, mode, system prompt, web search, and tool permissions without storing raw credentials in the database.
- Provider credentials live in app-scoped 0600 files outside the database and exports.
- The default plugin profile is conservative: read mode, host filesystem, shell, git, edit, and development tools disabled, and handoff or catalog permissions kept narrow.
- Tool calls always receive kernel context with the current app, user, permissions, and request id. Model-provided app or user identifiers are ignored.

Detailed integration rules live in `docs/polyglav.md`.

## Cross-Cutting Services

### Comments

Comments are generic rows tied to a registered target type and id plus an opaque JSON anchor validated by the target. Threads, replies, mentions, resolution, edit, moderation, attachments, and soft delete use the same schema for every target. Mentions and replies create notifications.

### Notifications

Notifications are an in-app inbox with unread counts, read and unread filters, app links, and optional delivery channels. The initial delivery implementation is in-app only. Email is a future module behind the delivery interface. Deduplication uses actor, app, entity, and type within a short window and never notifies the author about their own action. Invitation acceptance, access requests and decisions, membership changes, and app setting or lifecycle changes notify affected app users.

### Files

Files store validated metadata, content type, size, checksum, and owner. Uploads validate size, path, name, and type. App exports include files with hashes and exclude secrets, sessions, tokens, and notifications.

### Search

Search has local app scope, global hub scope, and optional web search. Indexers register with the kernel and project titles, snippets, and URLs into `search_documents`. FTS5 is the initial backend behind a search interface.

### Revisions And Trash

Revisions are generic snapshots for targets that register a revision handler. Trash uses soft deletion and registered trash handlers for restore and permanent purge. Disabling an app never purges data.

### Portability

An app archive contains manifest metadata, package and definition identity, selected app settings, kernel rows for the app, module rows, and files with hashes. Archives exclude secrets, sessions, tokens, and notifications. Import validates structure and limits, verifies the app definition exists, rejects an already installed definition without overwriting data, remaps identifiers, verifies file hashes, rebuilds search, and supports user mapping.

### Audit

Audit rows record security and admin actions with actor, action, entity, entity id, details, IP address, user agent, and timestamp. Sensitive values are never stored in audit details.

## Product Demo

`demo/index.html` is a self-contained interactive product demo with clearly simulated data. It uses hash routing, inline styles, an inline browser script, and inline SVG icons without network requests, external assets, a build step, or a server. The initial demo covers the shell, apps, Pages tree and editor with blocks and comments, Databases views, filters, sorts, record overlays, field management, search, notifications, and the current UI controls. It is separate from the running hub and never creates production seed data. Hosting it on a dedicated page is a later deployment step.

## Future Apps

Future apps are documented in `VISION.md`. They must use the extension contract without kernel edits. They own explicit tables or JSON documents with schema metadata, reuse module tables and UI through versioned dependencies, use registered comment targets, search indexers, revision and trash handlers, and agent tools.


Pages module tools (`pages.search`, `pages.get`, `pages.create`, `pages.update`, `pages.create_block`, `pages.update_block`) receive connection, app id, user id, and request id from the kernel. Arguments are bounded and validated, and permissions are checked before service calls.

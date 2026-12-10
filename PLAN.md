# Polyglav Hub Plan

Status: platform foundation and ordered work packages. Atomic tasks live in `TODO.md`. Architecture and contracts live in `docs/`.

## Direction

- Product name: Polyglav Hub.
- The hub is app-agnostic. Shared capabilities are modules. Domain products are apps that depend on modules.
- Polyglav is the central agent runtime and product app, not an optional sidecar.
- Apps are workspace and tenancy units. Do not add nested workspaces.
- Users install product apps from the catalog or restore them from archives. Users never create blank apps or choose module combinations.
- Each app definition has at most one installed instance in a hub.
- Modules are enabled for the hub and declare versioned contracts. Apps declare module dependencies. Modules are never configured per app.
- Packages are independently versioned. Reusable modules and product apps have separate package boundaries so dependency rules and safe updates remain explicit.
- Built-in and external Python packages follow the same trusted package contract.
- Comments, notifications, files, search, revisions, trash, and portability are generic services with registered targets and handlers.
- UI is monochrome, keyboard-friendly, server-rendered Jinja plus ES modules, plain CSS tokens, no build step.
- SQLite and FTS5 are development and test infrastructure. Keep a PostgreSQL path behind a storage boundary.
- No stage or phase labels. Work packages are ordered by importance and urgency.

## Model

- Kernel: identity, installed apps, membership, invitations, request access, RBAC, settings, package and module registries, UI shell, API, audit, extension runtime, and agent runtime bridge.
- Package: independently versioned trusted deployable bundle with manifest, entry, migrations, code, templates, static assets, and declared modules or app definitions.
- Module: shared hub capability such as blocks, pages, databases, comments, files, notifications, search, revisions, trash, or chat.
- App definition: installable product shape declared by a package with required modules, routes, nav, permissions, settings, tools, and portability hooks.
- App instance: installed app in a hub with members, declared settings, sidebar, and app-scoped data.

## Package Layout

Reusable module and product app boundaries are separate packages. Packages declare their own semantic versions and version constraints on every dependency.

- `blocks`: Blocks module with generic block tables, block types, ordering, services, and reusable drag-and-drop editor UI.
- `pages`: Pages module with page trees, page kinds, links, and backlinks. Depends on the Blocks module and composes its editor contract.
- `pages-app`: Pages app definition with navigation, screens, and product workflows. Declares direct dependencies on the modules it consumes.
- `databases`: Databases module with schema definitions, attributes, records, relations, query, view, filter, sort, export, and comment/revision/trash/portability handlers.
- `databases-app`: Databases app definition with navigation, screens, and product workflows.
- `chat`: Chat and assistant module with runtime adapter, streaming, permission broker, tool bridge, profiles, sessions, and context surfaces.
- `polyglav-app`: Polyglav app definition with full chat product surfaces.
- Kernel modules for comments, files, notifications, search, revisions, trash, audit integration, and portability remain reusable hub capabilities with versioned contracts.

The Blocks package owns the generic editor and content block tables. The Pages module owns only page semantics. The Pages app owns only product composition. Future apps can depend directly on Blocks without adopting Pages.

## Work Packages

### Platform Foundation

Documentation set, Python package and CLI entry point, configuration loading, database boundary, forward-only migrations, Flask application factory, API envelopes, request logging, security headers, health endpoints, test fixtures, real-server smoke script, Docker, and CI.

### Identity, Access, And App Model

Users, password hashing, sessions, CSRF, rate limits, API tokens, installed app records with definition ownership and one-instance constraints, memberships, invitations, join policies, request access for locked apps, owner, admin, member, and guest roles, instance administrators, editable instance settings, audit, and tenant and cross-app isolation tests.

### Extension Runtime And App Catalog

Package, module, and app manifests with independent versions and dependency constraints, trusted bundled and external package discovery through installed Python distribution metadata, compatibility checks, dependency graph persistence, reverse-dependency update diagnostics, module lifecycle, package and app migrations, catalog sync, empty-catalog installation, archive restoration checks, UI slots, registries, and fixture packages with tests.

### Shell And Hub Surfaces

Monochrome design tokens and themes, shell layout, sidebar, topbar, app switcher, user menu, auth screens, hub Home dashboard with editable widgets, Apps catalog, installed and locked app cards, open joining, request access, archive import, read-only app Packages diagnostics, app settings tabs for General, Access, and Packages, profile, hub settings, notifications inbox, search UI, and trash.

### Core Service Modules

Generic comments with threads, replies, resolution, mentions, and file attachments; files; notifications with a delivery interface; local and global search with indexers and web search configuration; revisions; trash; audit integration; and app archive export and import with ID remapping and file verification. Import restores an app only when its definition is not installed.

### Blocks And Pages Modules And Pages App

Separate `blocks`, `pages`, and `pages-app` packages. Blocks owns reusable block tables, services, block types, and drag-and-drop editor UI. Pages owns page trees, page kinds, metadata schemas, page links, backlinks, page and block comments, revisions, trash, and portability through module contracts. The Pages app supplies the product navigation and complete page editing screens.

### Databases Module And Databases App

Separate `databases` and `databases-app` packages. The module owns schema metadata, typed attributes, records, relations, cross-app page references with access checks, table, board, calendar, gallery, and list views, full filters and sorting, CSV export, record comments, revisions, trash, and portability. The app supplies the product navigation and complete designer, view, and record screens.

### Chat And Assistant Module

Embedded Polyglav runtime adapter, SSE event bus, UI sink, permission broker, cancellation, agent profiles and secret storage, tool bridge, plugin profile, safe Markdown, provider model loading where supported, attachments, retry and copy, suggestions, context reset, floating context-aware assistant, page and record chat surfaces, session indexing, and reduced HTTP fallback.

### Polyglav App

Installable Polyglav product app. Full-page chat sessions, streaming output, thinking and tool activity, permission prompts, session search, rename, export, delete, restore, agent profile settings, connection testing, app visibility, and tests.

### Product Demo

Self-contained interactive product demo at `demo/index.html` with supporting assets. It presents the complete interface and behavior with clearly simulated data, does not seed production hubs, and can be hosted on a dedicated page later.

### Hardening And Acceptance

Security review, schema and tenant invariants including cross-app references, accessibility coverage, reverse proxy and deployment checks, performance sanity, full real-server acceptance script including the product demo, current documentation, and verified acceptance evidence.

## Definition Of Done

- A fresh checkout installs, migrates, starts, and serves the hub.
- A user can register or accept an invite, sign in, install an app from the catalog, join an open installed app or request access, and switch installed apps.
- An app admin can manage declared settings, access, invitations, and request approvals and can inspect read-only package and dependency diagnostics. Module dependencies are explicit and never per-app configured.
- The package catalog shows installed versions, dependency constraints, reverse dependents, and safe update diagnostics for built-in and external packages.
- A user can edit pages with the shared drag-and-drop block editor and use Pages and Databases product apps.
- A user can chat with streaming output, thinking, tool calls, permission prompts, cancellation, and clear errors.
- The agent can call kernel tools and an app tool under the current app and user.
- Comments, notifications, files, search, revisions, trash, and portability work through registered targets and handlers.
- The product demo presents the complete interface without becoming production seed content.
- Every acceptance gate passes with evidence.
- The documentation set is small, current, and sufficient for a new team.

## References

- `VISION.md`
- `docs/architecture.md`
- `docs/modules.md`
- `docs/api.md`
- `docs/ui.md`
- `docs/polyglav.md`
- `docs/operations.md`

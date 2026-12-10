# Polyglav Hub TODO

Open tasks only. Grouping and order in `PLAN.md` decide what comes next. Finished tasks leave this file and are described in `CHANGELOG.md`.

## Platform Foundation

- [ ] Create the Python package, CLI entry point, and Flask application factory.
- [ ] Add configuration loading, logging, request ids, error handlers, and security headers.
- [ ] Add the DB-API boundary, connection management, transactions, and row mapping.
- [ ] Add the forward-only migration runner and the first kernel migration.
- [ ] Add migrate, status, and serve commands.
- [ ] Add health and version endpoints.
- [ ] Add test fixtures and a real-server smoke script.
- [ ] Add Dockerfile, compose example, CI workflow, and gitignore.
- [ ] Add README, INSTALL, VISION, AGENTS, PLAN, TODO, CHANGELOG, and MIT license.

## Identity, Access, And App Model

- [ ] Add users, password hashing, session cookies, CSRF, and rate limits.
- [ ] Add API tokens for automation.
- [ ] Add installed app records with definition ownership, one-instance constraints, and no blank-app creation.
- [ ] Add memberships, invitations, join policies, open joining, and request access for locked installed apps.
- [ ] Add owner, admin, member, and guest roles with a permission matrix.
- [ ] Add instance administrators and editable instance settings.
- [ ] Add audit logs for security and admin actions.
- [ ] Add tenant and cross-app isolation tests for every resource.

## Extension Runtime And App Catalog

- [ ] Define independently versioned package, module, and app manifest schemas and validators.
- [ ] Discover bundled and externally installed Python packages through distribution metadata.
- [ ] Add namespaced package, module, and app migrations.
- [ ] Persist dependency constraints and compute reverse dependents and safe update diagnostics.
- [ ] Add module dependency resolution and installation diagnostics.
- [ ] Add catalog listing and installation with one installed instance per app definition.
- [ ] Add app enable, disable, declared settings, and visibility lifecycle without per-app module configuration.
- [ ] Add module and app blueprints, navigation, static assets, and reusable UI slots.
- [ ] Add comment target, search indexer, revision, trash, export, widget, and agent tool registration hooks.
- [ ] Add a fixture package with a module and an app.

## Shell And Hub Surfaces

- [ ] Add monochrome design tokens and light and dark themes.
- [ ] Add the shell layout, sidebar, topbar, app switcher, user menu, dialogs, toasts, and empty states.
- [ ] Add inline SVG icons and the centralized English strings catalog.
- [ ] Add hub Home dashboard widgets and layout editing.
- [ ] Add Apps catalog, installed apps, locked apps, install, open join, request access, and archive import screens.
- [ ] Add app settings tabs for General, Access, and Packages with read-only dependency diagnostics.
- [ ] Add profile, hub settings, notifications, search, and trash screens.
- [ ] Add accessibility foundations, focus states, and skip navigation.

## Core Service Modules

- [ ] Add generic comments with target validation, threads, replies, mentions, resolution, and file attachments.
- [ ] Add files with validated storage and metadata.
- [ ] Add notifications with an inbox and delivery interface.
- [ ] Add local and global search with indexers and optional web search.
- [ ] Add revisions and trash handlers.
- [ ] Add app archive export and import with ID remapping, file verification, and installed-definition conflict checks.

## Blocks And Pages Modules And Pages App

- [ ] Add the separate Blocks package with generic block tables, block types, ordering, services, and drag-and-drop editor UI primitives reusable by any app.
- [ ] Add the separate Pages package depending on Blocks with page trees, page kinds, metadata schemas, page links, and backlinks.
- [ ] Add page and block comments, revisions, trash, search, and portability through module contracts.
- [ ] Add the separate Pages app package with navigation and complete page tree, editor, settings, history, comments, backlinks, trash, and archive screens.

## Databases Module And Databases App

- [ ] Add the separate Databases package with databases, typed attributes, records, relations, metadata designer, and cross-app page references with access checks.
- [ ] Add table, board, calendar, gallery, and list views with complete filters, sorting, and CSV export.
- [ ] Add record comments, revisions, trash, search, and portability through module contracts.
- [ ] Add the separate Databases app package with navigation and complete designer, view, record, history, comments, trash, and archive screens.

## Chat And Assistant Module

- [ ] Add the embedded Polyglav adapter and UI sink.
- [ ] Add the SSE event bus, permission broker, cancellation, and tool bridge.
- [ ] Add agent profiles, secret storage, provider model loading, and the safe plugin profile.
- [ ] Add attachments, retry and copy, suggestions, and context reset.
- [ ] Add floating context-aware assistant and page or record chat surfaces.
- [ ] Add the reduced HTTP runtime fallback with explicit capability limits.

## Polyglav App

- [ ] Add the separate Polyglav app package with full-page chat sessions, streaming, thinking, tools, and permissions.
- [ ] Add agent profile settings and connection testing.
- [ ] Add session search, rename, export, delete, restore, and visibility.

## Product Demo

- [ ] Add the complete interactive demo at `demo/index.html` with clearly simulated data and supporting assets.
- [ ] Verify the demo covers the complete interface without becoming production seed content.
- [ ] Provide a dedicated hosting entry point for the demo.

## Hardening And Acceptance

- [ ] Add security, schema invariant, tenant isolation, cross-app reference, and accessibility coverage.
- [ ] Add the full real-server acceptance script.
- [ ] Add deployment and reverse proxy checks.
- [ ] Verify documentation matches the implementation and record acceptance evidence.

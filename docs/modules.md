# Module And App Contracts

Status: author contract for modules, packages, and apps. Through v0.12.0 this covers manifest validation and discovery, dependency constraints and diagnostics, namespaced migrations, guarded package routes and static assets, lifecycle safeguards, lifecycle and uninstall hooks, slots and components, and the bundled Blocks, Pages, Databases, Chat, Pages app, Databases app, and Polyglav app packages. The Chat module owns the runtime adapter contract, event schema, permission broker, tool bridge, app-scoped profiles and secret storage, sessions, and assistant scope policy. The Polyglav app depends on Chat and supplies full-page chat, session, and settings screens.

## Concepts

- **Package**: independently versioned trusted deployable Python distribution discovered through installed distribution metadata or an explicit development path. A package contains a manifest, entry point, migrations, and exactly one module or app definition.
- **Module**: shared hub capability enabled once for the instance, such as blocks, pages, databases, comments, files, search, revisions, trash, notifications, or chat. A module owns its tables, services, contracts, and reusable UI primitives. Modules are not configured differently per app.
- **App definition**: installable product shape declared by a package, with required module version constraints, nav, routes, permissions, declared settings, widgets, tools, and portability hooks.
- **App instance**: one installed instance of an app definition in a hub with slug, members, declared settings, sidebar, routes, and app-scoped data. At most one instance of a definition exists per hub.
- **Kernel context**: services passed to package entry points and tool handlers. It carries registries and helpers without exposing mutable internals.

Dependencies point one way: apps depend on modules and kernel contracts. Modules depend on kernel contracts or explicitly declared modules. The kernel never imports packages, modules, or apps.

Reusable modules and product apps use separate packages. For example, `blocks`, `pages`, and `pages-app` are separate packages even though they ship together in one hub release. The Blocks module owns reusable block data and the drag-and-drop editor. The Pages module depends on Blocks for page content. The Pages app depends on the Pages module and other modules it consumes. Future apps can depend directly on Blocks.

## Package Manifest

A package manifest is JSON validated by the extension runtime. Required fields:

| Field | Purpose |
|---|---|
| `key` | Stable lowercase identifier for the package |
| `name` | Human-readable package name |
| `version` | Package semantic version independent of the hub version |
| `api_version` | Manifest API version supported by the kernel |
| `kernel_version` | Compatibility expression for hub versions |
| `description` | Short package description |
| `icon` | Inline icon key |
| `entry` | `module.path:register` callable that registers package contributions with kernel context |
| `modules` | Module definitions provided by the package |
| `apps` | App definitions provided by the package |
| `migrations` | Optional directory of namespaced forward-only SQL migrations |

Every package declares exactly one module or exactly one app definition. A package combining a reusable module and a product app is rejected, including in fixtures, so dependency ownership stays explicit. Manifest validation rejects unknown API versions, incompatible kernel ranges, duplicate keys, empty names, unsafe keys, malformed dependency expressions, invalid setting metadata, and invalid navigation declarations. Validation runs during catalog sync and before enabling a package.

## Dependency Versions And Updates

Every dependency declaration includes a module or package key and a semantic version constraint. App definitions declare every module they consume directly. Modules declare modules they consume directly.

- The catalog stores installed package versions, owning package for each module and app definition, package source, and every dependency edge and constraint.
- Dependency resolution reports missing, disabled, incompatible, and package-blocked dependencies with structured diagnostics.
- Dependencies are stored as individual edges in the catalog for modules, app definitions, and installed app instances. An installed app keeps the constraints captured at installation so later package metadata does not silently alter its requirements.
- Module API availability resolves the app’s declared module dependencies transitively, so a module depended on by one of the app’s modules is available without changing the app’s captured direct dependency constraints.
- Reverse dependents are derived from stored edges before a module or package update.
- An update or disable operation that would violate an enabled module or installed app is blocked until the dependent is updated or disabled. Installed apps use their captured dependency snapshot. Diagnostics name the dependent, required constraint, and available version.
- Package and module lifecycle changes are hub-level operations requiring the relevant hub permission with audit records. Disabling hides routes and contributions but never deletes module tables or app data.
- Migrations belong to the owning package and version. They are forward-only, checksummed, and namespaced as `package:<key>`, `module:<key>`, or `app:<key>` in `package_migrations`. A failing statement rolls back the entire migration.
- An update never changes an app's explicit module list. If an updated app definition requires a new module, it is a new versioned app definition and installation or update validates it explicitly.

## Module Definition

A module manifest declares:

| Field | Purpose |
|---|---|
| `key` | Globally unique lowercase module key |
| `name` | Human-readable module name |
| `version` | Module semantic version independent of the hub version |
| `description` | Short capability summary |
| `capabilities` | Machine-readable capability tags for diagnostics |
| `depends_on` | Other module keys with version constraints |
| `migrations` | Optional namespaced SQL directory |
| `permissions` | Optional permission keys granted to app roles |
| `settings` | Optional hub-level settings metadata, never per-app configuration |
| `slots` | UI slots, templates, and reusable UI primitives the module contributes |
| `routes` | Blueprints, templates, static assets, and API prefix conventions |
| `comment_targets` | Target types registered by the module |
| `search_indexers` | Indexer keys registered by the module |
| `revision_handlers` | Revision target types registered by the module |
| `trash_handlers` | Trash entity types registered by the module |
| `export_hooks` | Portability handlers registered by the module |
| `tools` | Agent tools registered by the module |
| `widgets` | Optional home widget providers registered by the module |

Modules are enabled for the hub. Enabling resolves dependencies, checks version constraints, applies migrations, registers contributions, and records the enabled state. Disabling hides routes and UI contributions and keeps data intact.

### Shared Module Tables

A module owns the tables for its reusable capability. Modules expose read and write services for those tables. Apps and other modules call those services and do not duplicate tables or behavior.

- The Blocks module owns generic block tables, block types, ordering, validation, services, and reusable drag-and-drop editor UI. Blocks are not tied to Pages.
- The Pages module owns page, page kind, link, and backlink tables. It composes Blocks for page content.
- The Databases module owns database, attribute, record, relation, view, and query data. It does not use EAV tables.
- A consuming app stores references to module records under its own app scope.
- Cross-app references carry source and target app identifiers and require access to both apps when read.

## App Definition

An app definition declares:

| Field | Purpose |
|---|---|
| `key` | Stable app definition key |
| `name` | Default app name derived from the definition |
| `version` | App semantic version independent of the hub version |
| `description` | Default description shown in app cards and install screens |
| `icon` | Inline icon key |
| `package_key` | Owning package key |
| `depends_on` | Required module keys with version constraints |
| `migrations` | Optional app schema migrations |
| `permissions` | App permission keys and default role grants |
| `nav` | App sidebar navigation items and routes |
| `slots` | App UI slot implementations such as landing page and sidebar content |
| `settings` | Declared app settings metadata stored per app instance |
| `comment_targets` | Target types registered per app instance |
| `search_indexers` | Indexers registered per app instance |
| `revision_handlers` | Revision handlers registered per app instance |
| `trash_handlers` | Trash handlers registered per app instance |
| `export_hooks` | Portability hooks registered per app instance |
| `tools` | Agent tools registered per app instance |
| `widgets` | Home widget providers available for app content |

App definitions never select alternate implementations of a module. If an app needs blocks, it declares the Blocks module dependency or depends on Pages, which declares Blocks. It uses the module contracts.

Installing an app validates:

1. No installed app instance already exists for the definition.
2. Every direct dependency module is enabled.
3. Every dependency version constraint is satisfied.
4. The package providing the app definition is enabled.
5. The derived slug is valid and unique.
6. Required migrations apply cleanly.

Missing or incompatible dependencies produce structured diagnostics naming the module key, required constraint, and available version or disabled state. Installation fails without partial rows. Installation derives name and slug from the definition. There is no user-supplied blank app definition form. Importing an archive is the only other creation path and requires an installed package providing the same definition and no existing instance.

App settings are declared by the definition with a supported type and optional default. Effective settings merge defaults with stored overrides, and unknown keys or invalid types are rejected. Users can change declared values and description or join policy where allowed, but cannot change app identity, module dependencies, or the module implementation set.

## Kernel Context And Registries

Enabled package entry points receive a context object with explicit registration methods. Loading is isolated: a failed entry clears every contribution it registered before the error. Disabled packages have their contributions removed.

- `add_blueprint(blueprint, prefix="")` registers web or API blueprints under the conventional app or module prefix. Blueprints remain guarded at request time: disabled packages, disabled modules, or app packages without an enabled installed instance return 404. App-package blueprints are tenant-scoped and must resolve an installed app through a `slug` or `app_id` route parameter; unauthenticated requests return 401, non-members return 403, and a route without a resolvable installed app returns 404.
- `add_template_globals(mapping)` and `add_template_filters(mapping)` expose safe template helpers.
- `add_slot(name, provider)` registers a UI slot provider.
- `add_component(name, provider)` registers reusable module UI primitives such as editor controls. Components use globally unique names, while slot providers use unique per-slot keys and render in registration order.
- `add_widget(provider)` registers a home widget metadata mapping with `key`, `title`, `description`, `icon`, `default_span`, and optional `render`. Widgets are listed only while their owning package is active.
- `add_settings_panel(panel)` registers an instance or app settings panel.
- `add_uninstall_handler(handler)` registers an active handler mapping with `key` and `cleanup(connection, app_id)`. It runs inside the uninstall transaction before kernel app rows are removed.
- `add_comment_target(target)` registers an active target handler with `key`, `exists(connection, app_id, target_id)`, `can_access(connection, app_id, target_id, user_id)`, `validate_anchor(connection, app_id, target_id, anchor)`, `title(connection, app_id, target_id)`, and `url(connection, app_id, target_id)`. Unknown or inactive targets are rejected.
- `add_search_indexer(indexer)` registers an active search indexer callable or mapping with `collect(connection, app_id)` returning document mappings. Indexers are skipped when inactive.
- `add_revision_handler(handler)` registers an active target handler with `key`, `exists(connection, app_id, target_id)`, optional `can_access(connection, app_id, target_id, user_id)`, and `restore(connection, revision)`.
- `add_trash_handler(handler)` registers an active handler with `key`, `restore(connection, entry)`, and `purge(connection, entry)` callbacks.
- `add_export_handler(handler)` registers an active portability handler mapping with `key`, `export(connection, app_id)`, and `import_(connection, app_id, data, file_ids)`. Import handlers return ID mappings used to remap core and nested snapshot references.
- `add_tool(tool)` registers an agent tool.
- `add_notification_channel(channel)` registers a delivery channel.

Plain values returned by slot or component providers are escaped; providers must return explicit Markup for intentional HTML. Registries reject duplicate keys for the same scope. A contribution registered by an app definition is active only while its package is active and its installed instance is enabled. A contribution registered by a module is active only while its package and module are enabled. Slot and component rendering checks current catalog state at render time and omits inactive providers.

## Package Discovery And Trust

- Built-in and external packages are trusted Python distributions discovered through the `polyglav_hub.packages` entry point group. Each entry point exposes the path to its package manifest.
- Explicit local package paths from `PACKAGES_DIRS` are a development override. The default list is empty and discovery never depends on the process working directory.
- Browser uploads of packages or executable code are never accepted.
- The catalog records source and version. Operators can inspect dependency constraints, reverse dependents, and update blockers before changing a package or module version.

## Data And Migration Rules

- Every tenant table created by a module or app includes `app_id TEXT NOT NULL REFERENCES apps(id)`.
- Shared tables spanning multiple apps also store `app_key TEXT NOT NULL` identifying the owning module or app.
- Module and app tables use a namespaced prefix to avoid collisions.
- Migrations are forward-only SQL files discovered in lexical order. Do not rewrite or drop shipped schema.
- Package, module, and app migration state is recorded with the owning key and checksum in `package_migrations`.
- Checksum mismatches stop migrations with a clear error.
- Use explicit tables for structured data. JSON documents are stored as text and validated in Python.
- Relations use join tables.
- Soft delete uses `deleted_at` and `deleted_by`.
- Indexes cover `app_id`, foreign keys, and frequent filters.
- Exports exclude secrets, sessions, tokens, and notifications.
- Migration SQL sticks to portable constructs where practical so a PostgreSQL track can follow.

## Service And API Boundaries

Modules expose Python services that apps call with an explicit connection, app id, user context, and request metadata. Services enforce app scope and permissions. Apps must not query module tables directly outside module service functions unless the module documents a read model for that purpose.

API resources live under `/api/v1`:

- Kernel resources use direct paths such as `/api/v1/apps` and `/api/v1/notifications`.
- App-scoped resources include the app id or slug in the path according to the kernel API conventions.
- Module endpoints used within an app route through the app-scoped prefix and check app context, membership, declared module dependency, and module permissions. Apps that do not declare a module dependency receive `404 not_found` from that module's app-scoped APIs.
- Responses use the standard success and error envelopes from `docs/api.md`.

Routes validate authentication, app membership, module enablement, and permissions before touching data. Mutating cookie requests require CSRF. JSON error responses use Kernel error codes.

Package static assets live only under the package root `static` directory. `/packages/<package_key>/static/<path>` is authenticated and checks active package or module state. `/a/<slug>/packages/<package_key>/static/<path>` additionally checks app membership and verifies that the app definition or captured module dependencies use that package. Path traversal or missing files return 404.

Projects registers comment targets for projects, tasks, milestones, and protocols. Target access checks project membership through the stored project grants before comments or files are returned.

## UI Contract

Modules and apps contribute server-rendered Jinja templates, plain CSS using the design tokens, and small ES modules. No build step or CDN assets are allowed.

- Shell placement: the hub owns the top-level layout, sidebar header, topbar, user menu, and assistant surfaces. Apps supply sidebar actions and content, page bodies, and package stylesheets through slots scoped to packages in the active app dependency closure.
- App sidebar: app navigation and app sidebar content show only app-specific items. Hub-level actions remain in the shell header and user menu.
- Hub-level pages hide app switching and keep app context empty.
- Reusable UI belongs to modules. The Blocks module provides the drag-and-drop editor and block controls. Apps compose those components and do not implement duplicate editors.
- Templates extend the shell layout or render named blocks and components from kernel component templates.
- Styles use CSS custom properties from the token file. Components use shared button, form, card, badge, dialog, toast, table, tab, empty state, and comment classes.
- Scripts are ES modules loaded with `type="module"`. No inline event handlers and no global namespace pollution.
- All user content is escaped. Agent Markdown renders through a safe subset.
- Labels, landmarks, keyboard paths, focus states, live regions, dialogs, and reduced motion follow `docs/ui.md`.
- User-facing strings are centralized in the locale catalog where kernel and package JavaScript and Python share them through the shared i18n module.

## Permission And Tool Rules

- Permission keys are lowercase and namespaced, such as `app.<key>.use` or `content.write`.
- Role grants are declared in manifests. The owner role always retains full app control.
- Tool schemas use JSON-compatible parameter metadata with descriptions and required fields.
- Tool handlers receive kernel-supplied app, user, permissions, and request id. Never trust model-provided app or user identifiers.
- Tool handlers enforce the same permissions as UI and API paths.
- Tools that write must be marked as write-class so the permission broker asks the user before execution.
- Tool results are plain data or safe Markdown strings. Do not return secrets.
- App secrets live in 0600 files outside the database and exports and are never returned by APIs or tools.

## Portability Contract

An app export handler provides:

- Export snapshot functions for its module and app tables using app scope.
- Import functions that accept remapped ids and write records for a restored app.
- Referenced user mapping for records that point at users.
- Snapshot remapping for cross-record identifiers.
- File inclusion handled through kernel file metadata and hashes.

Archive import validates limits, structure, definition key and exact version, dependencies, and not-installed state before writing. It verifies every checksum, writes files atomically with rollback cleanup, remaps core and hook IDs, maps users by email, rebuilds search, and audits. Imported app instances are fully enabled or fail without partial data. Portability handlers expose active `export` and `import_` hooks scoped to the app owning package and packages of modules in the app dependency closure; import hooks receive the old-to-new file ID map and return ID mappings for core reference remapping. Uninstall cleanup hooks follow the same dependency scope.

## Testing Contract

Every package, module, and app ships pytest coverage for:

- Manifest validation and dependency diagnostics.
- Dependency graph persistence, reverse dependents, and update blocking.
- Migration application, idempotence, checksum mismatch behavior, and app scope columns.
- Service permission checks and cross-app isolation.
- API envelope shape, validation errors, and auth failures.
- UI route rendering, escaping, and accessibility basics where routes exist.
- Comment, search, revision, trash, export, and tool registrations it declares.
- Reusable UI primitives and shared module services used from more than one app where applicable.

Fixture packages live under tests fixtures as separate module and app packages that prove discovery, migrations, dependency constraints, routes, static assets, settings, and registries without shipping production apps. A real-server smoke script covers the foundation path and grows with each work package.

## Verification Items For New Contributions

1. Manifest keys are globally unique and lowercase.
2. Every dependency has a version constraint and appears in the catalog graph.
3. `depends_on` constraints match enabled module versions.
4. Migrations are additive, namespaced, and recorded in `package_migrations`.
5. Every tenant table has `app_id` and scope filters.
6. Shared tables carry `app_key`.
7. Module tables and reusable UI are owned by the module rather than one app.
8. Services accept explicit connection and kernel context.
9. Routes check authentication, app membership, permissions, and module enablement.
10. UI contributions use slots, tokens, shared components, and module primitives.
11. User strings are centralized where required and content is escaped.
12. Registries have duplicate checks and lifecycle cleanup on disable.
13. Exports exclude secrets, sessions, tokens, and notifications.
14. Tests cover isolation, permissions, validation, and registration behavior.
15. Documentation for behavior lives in the existing docs set, not a new per-feature document.


## Package Template Namespaces

Package entries call `add_template_namespace(namespace, directory)` to expose reusable templates under `<namespace>/...`. The loader includes only templates belonging to packages active in the current hub state and rejects traversal outside the registered directory.


## Blocks Module

The Blocks module owns generic block rows keyed by app, container type, container id, ordered position, JSON properties, and soft deletion. `add_block_type` registers available types and optional validators; `add_block_container` registers existence, access, and change hooks. Built-in types cover headings, paragraphs, lists, todos, quotes, code, callouts, dividers, files, and images. File and image blocks validate app-scoped file references.


## Pages Module

Pages owns page-kind schemas, nested page trees, and page links. Page metadata is validated against each app's page kind fields. Moves reject self-parenting and cycles, and subtree helpers list descendants for recursive operations. The module's default page kind is the structural `document` kind, created on demand without seeded content.


Pages registers the `pages.page` block container and the `page_link` block type. Active page_link blocks rebuild derived page links on every create, update, delete, or reorder. Backlink queries join only active source and target pages in the same app, while soft-deleted blocks remove their links and remain recoverable as block history.


Pages registers comment targets `pages.page` and `pages.block` with existence, membership access, anchor validation, title, and route hooks. Page anchors may reference an active block on that page; block anchors are empty. Threads, attachments, mentions, and notifications use the core comments service.


Pages registers the `pages.page` revision handler. Snapshots contain page metadata, ordered blocks, and derived page links. Autosave snapshots coalesce for the same actor and reason within a short window; explicit snapshots create numbered history entries. Restoring saves a recoverable pre-restore snapshot, replaces active blocks, and rebuilds links.


Pages registers the `pages.page` trash handler. Deleting a page soft-deletes its recursive subtree, its active blocks, and affected page links in one trash entry. Restoring recovers subtree pages, the blocks removed with that action, and rebuilt links. Admin purge permanently removes only entries in the trashed subtree and leaves other apps untouched.


Pages registers the `pages.data` export and import hook for page kinds, active page trees, ordered blocks, and page links. Import creates new page, block, and kind identifiers; remaps parent references, page links, file/image properties, comment targets and anchors, and revision targets and snapshot data. Blocks and Pages each register uninstall cleanup handlers for their own tables.


## Pages App Package

The separate `pages-app` package declares the installable Pages app definition, content-first sidebar action and content slots without duplicate manifest navigation, package templates/assets, landing slot, and app-scoped product screens. It directly depends on both the `pages` and `blocks` modules, loads its stylesheet through the scoped app head slot, and does not add Pages routes or editor markup to the kernel.


## Databases Module

The Databases module owns databases, typed attributes, records, views, relation join rows, and page-reference join rows. Attribute types are text, number, checkbox, date, datetime, date range, datetime range, select, multi-select, relation, page reference, and read-only rollup fields. A rollup reads a relation field and computes a count or finished percentage from the related records. Datetime values require a timezone, and ranges validate ordered start and end values. Schema changes that conflict with existing values return `409 conflict`. Managed databases can lock their schema so package services may create and update records while attribute changes return `409 conflict`. Records have an intrinsic title, typed scalar JSON values, relation joins, and explicit cross-app page references. It registers `databases.record` comment, revision, and trash targets, `databases.database` trash cleanup, a search indexer, bounded agent tools, `databases.data` portability hooks, CSV export, and uninstall cleanup.

Its module API uses `app_module_required("databases", ...)` and its tools verify trusted kernel context. The module declares `pages >=0.1.0`; page references resolve only for actors with access to both the database app and the target page's app. Export and cleanup hooks are scoped through the app package dependency closure.

## Databases App Package

The separate `databases-app` package declares the installable `databases` app definition depending on `databases >=0.1.0`. It owns package templates, static CSS and JS, landing and sidebar slots, database index and creation, table/board/calendar/gallery/list views, record editor side/dialog/full modes, filters and sorting controls, designer fields/views, record comments and history, CSV actions, and database trash controls without adding product routes to the kernel.

## Chat Module Contract

The `chat` package provides the Chat module. It owns chat profiles, sessions, turns, assistant event normalization, permission decisions, scope tool filtering, and app-scoped workspace and credential directories. The Polyglav app declares a direct `depends_on` constraint on Chat. App routes and tools remain guarded by app membership and permissions. Assistant `app` scope lists and executes only tools whose package belongs to the current app's dependency closure; `all` scope rechecks access to the target app for each tool call; `web` scope exposes no hub or app tools. Credentials live in 0600 files outside SQLite and exports. Archive hooks export non-secret profile metadata only; uninstall cleanup removes module rows and app-scoped agent and secret directories.

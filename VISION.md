# Polyglav Hub Vision

Polyglav Hub is a self-hosted, app-agnostic application platform. It gives a small team identity, access control, shared services, a consistent monochrome interface, and a central Polyglav agent runtime. Domain products are installed as apps. Shared capabilities are provided by modules that apps depend on.

## Principles

- One hub instance serves one team with multiple installed apps.
- An app is the workspace and tenancy unit. There are no nested workspaces inside apps.
- A user installs product apps from the catalog or restores them from archives. A user does not create blank apps or combine modules and configuration into a custom app.
- Each app definition has at most one installed instance in a hub.
- App names and slugs come from the app definition. Installed apps have declared settings, not user-selected module sets.
- Modules provide reusable capabilities, data tables, services, and UI primitives to every app that depends on them. Apps declare module dependencies and version constraints and never configure modules per app.
- Blocks are a shared module. Apps that need structured content use the Blocks tables, services, and drag-and-drop editor instead of implementing their own block editor.
- Packages are independently versioned units. Modules and product apps can live in separate packages so dependencies and safe updates are explicit.
- The platform supports built-in and externally installed Python packages through the same trusted package contract.
- The kernel stays small and exposes explicit registries instead of app-specific branches.
- Polyglav is the central agent runtime and product app, not an optional chat sidebar.
- Data stays local and explicit. Use JSON documents with schema metadata where appropriate and explicit domain tables for structured records.
- The interface is monochrome, keyboard-friendly, responsive, and accessible in light and dark themes.
- The stack has no build step and no CDN assets: server-rendered pages with small ES modules and plain CSS tokens.
- Packages are trusted code installed by deployment or command line. Browser uploads are never executed.
- No seeded demo content. Fresh installations start with useful empty states.

## Platform Model

| Concept | Responsibility |
|---|---|
| Kernel | Identity, installed apps, membership, invitations, request access, RBAC, settings, registries, UI shell, API, audit, extension runtime, and agent runtime bridge |
| Package | Independently versioned trusted deployable Python distribution with a manifest, code, migrations, and declared modules or app definitions |
| Module | Shared capability enabled for the hub such as blocks, pages, databases, comments, files, search, revisions, trash, notifications, or chat |
| App definition | Installable product shape declared by a package with required module dependencies, routes, navigation, permissions, settings, tools, and portability hooks |
| App instance | One installed instance of an app definition in a hub with members, declared settings, and app-scoped data |

Packages declare every dependency with a version constraint. The catalog retains the dependency graph so operators can see which app or module requires which module version and can block incompatible updates.

## Product Apps

### Polyglav

The Polyglav app is the central agent product and exercises the runtime end to end. It provides:

- Full-page chat with sessions, search, rename, export, delete, and restore.
- Streaming output with thinking, tool activity, usage, status, and errors.
- Interactive permission prompts for write-class tools.
- Agent profile settings for provider, model, mode, system prompt, web search, and tool permissions.
- Local and global search across chats.

The hub exposes the shared chat module as a floating context-aware assistant on hub and app pages, and as contextual chat surfaces for apps that register context providers. The assistant offers app, all-apps, and web-only scopes with server-enforced tool and context isolation.

### Pages

Pages is an installable product app for nested pages, typed pages, and block content. The Pages module owns page trees, kinds, links, and backlinks and depends on the Blocks module for shared block tables, services, and the drag-and-drop editor. The Pages app package supplies the product navigation and screens.

### Databases

Databases is an installable product app for schema-designed records, relations, and views. The Databases module owns reusable database tables and services, including typed attributes, records, queries, filters, sorts, views, and CSV export. The Databases app package supplies the product navigation and screens. Database page attributes use explicit cross-app references that check access to both apps.

## Future App Sketch: Projects

Projects is a project management app built on the blocks, databases, calendar, comments, files, notifications, chat, search, revisions, and trash modules. This is a vision sketch; domain decisions remain open.

Expected shape:

- Projects with descriptions, status, ownership, dates, and members.
- Nested project documents built from shared blocks, comments, files, and revisions.
- Protocols as typed single pages with metadata such as project reference, datetime range, locations, attendees, type (call or meeting), previous protocol in a series, and computed values such as detected tasks and completion grade.
- Milestones, work packages, and tasks as structured records with relations, assignees, dates, status, priorities, and progress.
- A calendar aggregating protocol time ranges, task dates, and milestones.
- Views such as table, board, calendar, gallery, and list, with a metadata designer for extending schemas without code.
- Task extraction from task blocks in documents and protocols.
- Agent tools that read and update project content under the current user and app.

## Product Demo

The interactive product demo at `demo/index.html` presents the full interface and behavior with clearly simulated data. Expanding coverage and hosting it on a dedicated entry point remain follow-up work. The demo is never installed as production seed content.

## Future App Families

These are documented directions, not committed specifications:

- Media library: file-centric collections, previews, metadata, and tags.
- File storage: folders, sharing, versions, and quotas.
- Personal accounting: accounts, transactions, categories, budgets, and reports.
- Time management: timers, timesheets, and summaries.
- Calendars: events, recurrence, reminders, and calendar views.
- Planning: projects, tasks, dependencies, boards, and timelines.
- SMTP delivery for invitations, mentions, and digests.

Future app data rules:

- No universal entity, attribute, value core.
- Apps own explicit tables or JSON documents with schema metadata.
- Relations use join tables.
- Comments use registered targets.
- Search uses registered indexers.
- Revisions and trash use registered handlers.
- Agent access uses registered tools with kernel-supplied app and user context.

## Non-Goals

- Forms, workflow automation, runs, triggers, document generation, and config draft or publish flows in the kernel.
- Real-time collaborative editing.
- OAuth, SSO, object storage, and multi-node clustering in early versions.
- Email delivery without a module and explicit configuration.
- Making SQLite a multi-writer production database.

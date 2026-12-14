# Polyglav Hub TODO

Open tasks only. Grouping and order in `PLAN.md` decide what comes next. Finished tasks leave this file and are described in `CHANGELOG.md`.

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

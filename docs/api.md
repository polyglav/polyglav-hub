# API

Status: v0.12.0 adds hub role and user management APIs, app install permission enforcement, app-scoped chat session and profile APIs, and hub-wide assistant turns with SSE events. Databases APIs remain under app-scoped prefixes and require the app to declare the `databases` module dependency.

## Base Path

All JSON resources live under `/api/v1`. Health probes live at root paths `/healthz` and `/readyz` so deployment tooling does not depend on API versioning.

## Envelopes

Every `/api/v1` response uses one of two envelopes.

Success:

```json
{
  "data": {"...": "..."},
  "meta": {"request_id": "..."}
}
```

List resources place items in `data` with pagination metadata in `meta`:

```json
{
  "data": [{"...": "..."}],
  "meta": {"request_id": "...", "limit": 50, "offset": 0, "total": 1}
}
```

Error:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Name is required",
    "details": {"field": "name"}
  },
  "meta": {"request_id": "..."}
}
```

- `meta.request_id` is always present and matches the `X-Request-ID` response header.
- A supplied `X-Request-ID` is echoed when it matches `[A-Za-z0-9._-]{1,128}`. Otherwise the server generates a new id.
- Error responses set `Cache-Control: no-store`.
- `details` is optional and omitted when absent.
- Health probes return plain JSON objects without envelopes because they are deployment endpoints outside `/api/v1`.

## Error Codes

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `bad_request` | Malformed request |
| 401 | `unauthorized` | Missing or expired credentials |
| 403 | `forbidden` | Authenticated but not allowed |
| 404 | `not_found` | Resource does not exist in scope |
| 405 | `method_not_allowed` | Method not supported |
| 409 | `conflict` | Unique or state conflict |
| 413 | `payload_too_large` | Upload or body exceeds limit |
| 415 | `unsupported_media_type` | Unsupported content type |
| 422 | `validation_error` | Semantic validation failed |
| 429 | `rate_limited` | Rate limit reached |
| 500 | `internal_error` | Unhandled server error |
| 502 | `upstream_error` | External provider or service failure |

Application code raises `ApiError(code, message, status, details)` or returns explicit errors. Unexpected exceptions log with the request id and return `internal_error` without leaking internals. Mutating cookie-authenticated requests without a matching CSRF token return `403 csrf_failed`.

## Authentication

Two credential types are supported:

- Browser cookie sessions. Cookies are HttpOnly, SameSite Lax, and Secure in production. Session lifetime is configurable. Mutating requests require a CSRF token sent as the `X-CSRF-Token` header for JSON requests or `_csrf` form field for HTML forms.
- Bearer API tokens for automation, with explicit scopes and revocation.

The CSRF endpoint returns a token bound to the current session. Unauthenticated requests to protected resources return `401 unauthorized`. Authenticated requests without permission return `403 forbidden`.

Rate limits cover login and registration by client address and account identifier. Rate-limited responses return `429 rate_limited` with retry metadata in `details`.

## Request IDs And Logging

Middleware assigns a request id to every request before routing and attaches it to the response and log filter context. Log lines include timestamp, level, logger name, request id, and message. The request id is safe to expose to clients and is used to correlate error reports.

## Security Headers

Responses include:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: no-referrer`
- `Permissions-Policy: camera=(), geolocation=(), microphone=()`
- `Content-Security-Policy` allowing same-origin scripts, styles, connections, forms, images, and data images, with frame ancestors denied.
- `Strict-Transport-Security` when secure URLs are preferred and the request is secure.

Health and API responses set `Cache-Control: no-store`.

## Foundation Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Process liveness with status and version |
| GET | `/readyz` | Database existence and migration readiness |
| GET | `/api/v1/meta` | API name, version, API version, and implemented capabilities |

`/readyz` returns `503` with `status` set to `not_ready` and a reason or pending and mismatched migration lists when not ready. `/api/v1/meta` returns `data` with `name`, `version`, `api_version`, and `capabilities`.

## Identity Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/auth/csrf` | Issue a signed CSRF token and cookie |
| POST | `/api/v1/auth/register` | Register an account when registration is allowed. The first account receives the built-in administrator hub role and a session cookie is set |
| POST | `/api/v1/auth/login` | Authenticate with email and password, apply rate limits, set a session cookie, and audit the login |
| POST | `/api/v1/auth/logout` | Revoke the current session, audit logout, and clear the session cookie |
| GET | `/api/v1/auth/session` | Return the current user, authentication method, and cookie session metadata |

Registration accepts `email`, `display_name`, and `password`. Login accepts `email` and `password`. Successful registration returns `201`; login and session return `200` with `data.user` and `data.session` where applicable. Users never include password hashes. Mutating cookie requests require the `X-CSRF-Token` header or `_csrf` form field matching the CSRF cookie.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/me` | Return the authenticated user |
| PATCH | `/api/v1/me` | Update display name and email with uniqueness checks and audit |
| POST | `/api/v1/me/password` | Verify current password, update hash, revoke other sessions, audit |

Profile updates accept `display_name` and `email`. Password change accepts `current_password` and `new_password` and returns `422 validation_error` with field details when the current password is wrong or the new password violates policy.

## Installed Apps

Apps are created only by installing a packaged catalog definition or restoring an archive. There is no blank-app creation endpoint, no rename or slug change, and no immediate delete endpoint. App name and slug come from the definition.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps` | List installed accessible apps and unavailable installed app summaries for the current user |
| GET | `/api/v1/apps/<app_id>` | Return an installed app and the current membership |
| PATCH | `/api/v1/apps/<app_id>` | Update declared description and join policy; identity and module fields are rejected |
| POST | `/api/v1/apps/<app_id>/join` | Join an installed open app as a member |
| POST | `/api/v1/apps/<app_id>/access-requests` | Request access to an installed invite-only app |

`unavailable_apps` entries include public app-card fields and join policy but omit owner and installation details. Attempts to change `name`, `slug`, `definition_key`, or `install_origin` return `422 validation_error`. Open apps reject access requests and invite-only apps reject direct joins.

## App Definitions And Installation

Signed-in users can list packaged app definitions. Installing requires `hub.apps.install`, which only the administrator role has by default. Installation derives the app name, slug, description, join policy, version, and dependency snapshot entirely from the definition. There is no blank-app creation endpoint and no user-supplied definition or slug parameter.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/app-definitions` | List catalog definitions with version, dependencies, installed state, installability, and structured diagnostics |
| POST | `/api/v1/app-definitions/<definition_key>/install` | Install the definition as one app instance owned by the caller; requires `hub.apps.install` |

Installing checks the owning package, every required module version, the one-instance-per-definition rule, and package migration readiness. Dependency failures return `409 conflict` with `details.diagnostics`. Installing when the definition already has an instance returns `409 conflict` with `details.field = definition_key`. Successful installation returns `201`, stores the definition version, snapshots dependency constraints for the installed app, creates the owner membership, and audits `app.installed`.

## App Settings

Installed apps expose only settings declared by their app definition. Effective values include manifest defaults and stored overrides. Unknown keys and wrong types return `422 validation_error` with the setting key in `details.field`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/settings` | Return effective settings and declared setting metadata |
| PATCH | `/api/v1/apps/<app_id>/settings` | Validate and persist declared setting overrides with audit |

Both require `app.settings.manage`. Settings never change module dependencies or module implementations.

## App Enablement And Visibility

Disabling an installed app hides it from lists and blocks direct app routes without deleting memberships, settings, dependency snapshots, or module data. An owner or administrator can re-enable it. Per-user visibility hides an app from that user's app lists and denies direct use while preserving owner and administrator access to settings for restoration.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/apps/<app_id>/disable` | Disable an active installed app and audit the change |
| POST | `/api/v1/apps/<app_id>/enable` | Re-enable a disabled app for a member with `app.settings.manage` |
| PUT | `/api/v1/apps/<app_id>/visibility/<user_id>` | Set per-user visibility with `{"visible": true|false}` and audit |

Disabled apps are excluded from accessible and unavailable app summaries and from open joining. Visibility false is also excluded from those summaries. A hidden member receives `404 not_found` on direct access; owners and administrators retain settings access.

## App Package Diagnostics

App members with `app.read` can inspect read-only package health for an installed app. The response exposes the installed and catalog app versions, owning package metadata, required modules with available versions and constraints, filtered reverse dependents, and installed-app diagnostics. Filesystem paths, executable entries, secrets, and other installed apps' identifiers are never returned.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/packages` | Return read-only package dependency and health diagnostics for an installed app |

Reverse dependents are limited to catalog modules and app definitions plus the current app instance. Package and module lifecycle changes remain hub-level operations gated by hub permissions.

## Files

Files are app-scoped, validated, stored locally under the data directory, and identified by UUID. API metadata omits storage paths. Uploads use multipart form data and enforce configured size and content-type validation.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/files` | List active files for the app |
| POST | `/api/v1/apps/<app_id>/files` | Upload `file` with size, name, and content-type checks |
| GET | `/api/v1/apps/<app_id>/files/<file_id>` | Download the file with a safe Content-Disposition header |
| DELETE | `/api/v1/apps/<app_id>/files/<file_id>` | Soft delete file metadata and audit the action |

Read endpoints require `content.read` and writes require `content.write`.

## Comments

Comments use registered active target handlers with existence, access, anchor validation, title, and URL hooks. Lists include author metadata and attachment summaries. Replies must match the parent target, mentions notify app members, and replies notify the parent author.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/comments?target_type=&target_id=` | List active comments and replies for a target |
| POST | `/api/v1/apps/<app_id>/comments` | Create a comment or reply with opaque anchor, body, optional parent, and attachment IDs |
| PATCH | `/api/v1/apps/<app_id>/comments/<comment_id>` | Edit the author's comment; owners and admins can moderate |
| POST | `/api/v1/apps/<app_id>/comments/<comment_id>/resolve` | Resolve or reopen a thread with `resolved` boolean |
| DELETE | `/api/v1/apps/<app_id>/comments/<comment_id>` | Soft delete the author's comment; owners and admins can moderate |
| POST | `/api/v1/apps/<app_id>/comments/<comment_id>/attachments` | Attach an existing same-app file by `file_id` |
| DELETE | `/api/v1/apps/<app_id>/comments/<comment_id>/attachments/<file_id>` | Detach a file from the comment |

Comment writes require `comments.write`; reads require `content.read`. The reusable `comments_panel` macro renders threaded comments, status badges, attachment chips, and a composer.

## Notifications

Notifications are user-scoped inbox rows with optional app context. Creation suppresses self-notifications, deduplicates by actor, type, app, entity, and window, and dispatches only active registered delivery channels in isolation.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/notifications` | List the current user's notifications with `app_id`, `unread`, `limit`, and `offset` filters plus totals |
| GET | `/api/v1/notifications/unread-count` | Return unread count with optional `app_id` |
| POST | `/api/v1/notifications/<notification_id>/read` | Mark one owned notification read |
| POST | `/api/v1/notifications/read-all` | Mark all owned unread notifications read with optional `app_id` |

All endpoints require authentication. A notification owned by another user is reported as `404 not_found`.

## API Tokens

Bearer API tokens authenticate automation without cookies or CSRF. Tokens use the `pgh_` marker prefix, are stored only as SHA-256 hashes, and reveal the raw token once at creation. Scopes are stored as metadata and validated against lowercase dotted or dashed identifiers; the default scope is `*`. Expired or revoked tokens are rejected with `401 unauthorized`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/tokens` | List active tokens for the current user without secrets |
| POST | `/api/v1/tokens` | Create a token from `name`, optional `scopes`, and optional future `expires_at`; returns the raw token once |
| DELETE | `/api/v1/tokens/<token_id>` | Revoke a token owned by the current user |

Session responses include `api_token` when authenticated by bearer token and `session` when authenticated by cookie.

## Instance Settings

Hub users with settings read or manage permission can read or update editable runtime settings. Deployment configuration values are shown without secrets; `SECRET_KEY` and `WEB_SEARCH_TOKEN` report only `set` or `unset`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/instance/settings` | Return editable settings and non-secret deployment summary |
| PATCH | `/api/v1/instance/settings` | Validate and persist updates with audit |

Editable keys: `ALLOW_REGISTRATION` boolean, `BASE_URL` HTTP or HTTPS URL, `INVITATION_LIFETIME_DAYS` 1 to 365, `MAX_UPLOAD_BYTES` at least 1048576, `PASSWORD_MIN_LENGTH` 8 to 128, and `SESSION_LIFETIME_DAYS` 1 to 365. Stored values override deployment defaults at request time.

## Invitations

Invitations are link-only and never send email. The kernel stores only token hashes and returns the generated URL once at creation. Roles are `admin`, `member`, or `guest`; invitations cannot grant `owner`. Pending duplicates and existing member emails conflict.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/apps/<app_id>/invitations` | Create an invitation for `email` and `role`, returning `invitation` and `invite_url` |
| GET | `/api/v1/apps/<app_id>/invitations` | List invitations with computed `pending`, `accepted`, `revoked`, or `expired` status; `pending=1` filters pending only |
| DELETE | `/api/v1/apps/<app_id>/invitations/<invitation_id>` | Revoke an unaccepted invitation |
| GET | `/api/v1/invitations/<token>` | Publicly preview app name, invited email, role, status, and expiry without exposing invitation identifiers |
| POST | `/api/v1/invitations/<token>/accept` | Accept an invitation as the signed-in user whose email matches the invitation |

Creation and revocation require `app.invite`. Listing requires `app.members.read`. Acceptance requires authentication, a matching normalized email, an unexpired unrevoked token, and no existing membership. Expiry defaults to `INVITATION_LIFETIME_DAYS` and generated URLs use `BASE_URL`.

## Access Requests

Installed invite-only apps accept access requests from authenticated non-members. Requests create no membership until an authorized app administrator approves them. Open apps reject access requests in favor of direct joining.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/me/access-requests` | List the current user's access requests and statuses |
| POST | `/api/v1/apps/<app_id>/access-requests` | Request access to an installed invite-only app with an optional message |
| GET | `/api/v1/apps/<app_id>/access-requests` | List app access requests; `status=pending` filters pending requests |
| POST | `/api/v1/apps/<app_id>/access-requests/<request_id>/approve` | Approve a pending request and create a member membership |
| POST | `/api/v1/apps/<app_id>/access-requests/<request_id>/deny` | Deny a pending request |
| POST | `/api/v1/apps/<app_id>/access-requests/<request_id>/cancel` | Cancel the requester's own pending request |

Listing requires `app.members.read`. Approval and denial require `app.members.manage`. Only the requester can cancel a pending request. A user can have one pending request per app.

## Memberships And Roles

App memberships use the `owner`, `admin`, `member`, and `guest` roles. Only owners can grant, change, or remove owner roles, and the last owner cannot leave or be removed. Users cannot change their own role or remove themselves through member administration.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/members` | List app members with user summary and role |
| PATCH | `/api/v1/apps/<app_id>/members/<user_id>` | Change a member role with owner and last-owner protections |
| DELETE | `/api/v1/apps/<app_id>/members/<user_id>` | Remove another member where permitted |
| POST | `/api/v1/apps/<app_id>/leave` | Leave an app unless the caller is the last owner |

Member listing requires `app.members.read`. Role changes and removals require `app.members.manage`.

## Hub Roles And Users

Hub-wide permissions are separate from app roles. Built-in `administrator` has every hub permission and `member` has none. Custom roles may grant any subset of `hub.settings.read`, `hub.settings.manage`, `hub.users.read`, `hub.users.manage`, `hub.roles.read`, `hub.roles.manage`, `hub.packages.read`, `hub.packages.manage`, and `hub.apps.install`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/instance/roles` | List hub roles with permissions |
| POST | `/api/v1/instance/roles` | Create a custom hub role |
| GET | `/api/v1/instance/roles/<role_id>` | Show one hub role |
| PATCH | `/api/v1/instance/roles/<role_id>` | Update a custom role |
| DELETE | `/api/v1/instance/roles/<role_id>` | Delete an unassigned custom role |
| GET | `/api/v1/instance/users` | List users with roles, optional `q`, `status` (`active` or `deleted`), `limit`, and `offset` |
| GET | `/api/v1/instance/users/<user_id>` | Show one user with hub roles |
| PUT | `/api/v1/instance/users/<user_id>/roles` | Replace hub roles using role keys |
| POST | `/api/v1/instance/users/<user_id>/disable` | Disable an account and revoke sessions |
| POST | `/api/v1/instance/users/<user_id>/enable` | Re-enable a disabled account |
| DELETE | `/api/v1/instance/users/<user_id>` | Soft delete an account and revoke sessions |
| POST | `/api/v1/instance/users/<user_id>/restore` | Restore a soft-deleted account |

System roles cannot be changed or deleted. Assigned roles cannot be deleted. The last active user with user or role management permissions cannot be demoted or disabled.

## Extension Packages And Modules

Package, module, and app-definition catalog entries are managed by hub permissions `hub.packages.read` and `hub.packages.manage`. Package and module lifecycle changes are hub-level operations and never happen per app. The catalog response omits executable entry paths and filesystem manifest paths.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/extensions/packages` | List packages, modules, app definitions, and persisted dependency edges |
| POST | `/api/v1/extensions/packages/<key>/enable` | Enable a package and audit the change |
| POST | `/api/v1/extensions/packages/<key>/disable` | Disable a package when no installed app or active module depends on it |
| POST | `/api/v1/extensions/modules/<key>/enable` | Enable a module after checking its package and dependency constraints |
| POST | `/api/v1/extensions/modules/<key>/disable` | Disable a module when no active module or installed app depends on it |

Unsafe disables return `409 conflict` with `details.dependents`. Modules with missing, disabled, or incompatible dependencies remain disabled and return `details.diagnostics`. Changes are audit logged.

## Package Routes And Static Assets

Package entry points register trusted blueprints with kernel context. Their package ownership is recorded so requests to disabled packages, disabled modules, or app packages without an enabled installed instance return `404 not_found`. App-package blueprints must resolve an installed app from a `slug` or `app_id` route parameter; missing authentication returns `401`, non-members return `403`, and missing or mismatched apps return `404`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/packages/<package_key>/static/<path>` | Serve an authenticated module package static asset when the package is active |
| GET | `/a/<slug>/packages/<package_key>/static/<path>` | Serve an app-scoped static asset only to app members or authorized users whose app uses that package |

Static serving rejects path traversal and missing files with `404`. Package assets never expose manifest entry paths.

## Dashboard

Each user has an editable hub widget layout. Built-in widgets cover pending access requests and unread notifications for the Needs attention widget, and open comment threads for the Open comments widget. Active extension widgets registered through `add_widget` are merged into available choices. Widgets requiring unavailable modules are not listed.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/dashboard` | Return the effective widget layout and whether it is customized |
| PUT | `/api/v1/dashboard` | Validate and save widget order, enabled state, and widths of 4, 6, or 12 columns |
| DELETE | `/api/v1/dashboard` | Reset the current user's layout to defaults |

Layouts are scoped per user and audit logged on change.

## Search

Search is access-filtered per user. Global scope returns only documents from installed apps the user can access and see. App scope requires membership and the app id. Web scope uses the configured endpoint and reports whether one exists.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/search?q=&scope=global|app|web&app_id=&limit=&offset=` | Return query, scope, paginated local results, optional web results, and configuration state |

Queries are tokenized to safe terms before FTS matching. Snippets are plain text; UI highlighting escapes content and inserts `<mark>` around matched tokens. Results link only to local paths or HTTP(S) URLs.

## Revisions

Revisions are generic numbered snapshots for targets with active revision handlers. Recording requires target existence and optional access checks; restoring invokes the active handler.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/revisions?target_type=&target_id=&limit=&offset=` | List revisions newest first with pagination |
| POST | `/api/v1/apps/<app_id>/revisions` | Record a snapshot with target type, target id, JSON data, and optional reason |
| GET | `/api/v1/apps/<app_id>/revisions/<revision_id>` | Show one snapshot in app scope |
| POST | `/api/v1/apps/<app_id>/revisions/<revision_id>/restore` | Restore a snapshot through its active handler |

Read endpoints require `content.read`; writes require `content.write`. Unknown or inactive handlers return `422`, missing targets return `404`, and inaccessible targets return `403`.

## Trash

Trash entries reference active registered handlers and remain app scoped. Restore and purge invoke the registered handler in the current transaction.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/trash?limit=&offset=` | List soft-deleted entries newest first |
| POST | `/api/v1/apps/<app_id>/trash/<entry_id>/restore` | Restore an entry through its active handler |
| DELETE | `/api/v1/apps/<app_id>/trash/<entry_id>` | Permanently purge an entry through its active handler |

Listing requires `app.read`; restore and purge require app administrator settings permission. Unknown or inactive handlers return `422`, and missing or cross-app entries return `404`. The app Trash screen is linked from the app overflow menu and exposes actions only to administrators.

## Archive Export

Archive export requires `app.export`, is bound to an installed app definition, and excludes secrets, sessions, API tokens, notifications, invitations, audit logs, and trash entries. Active export hooks are included only when their package owns the app or supplies a module in the app dependency closure. Stored files are verified against their SHA-256 checksums before export.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/export` | Download a ZIP archive with manifest, app data, and verified file blobs |

The web General settings screen exposes the same archive download. Operators can use `polyglav-hub export --app APP_ID --out ARCHIVE.zip`.

## Archive Import

Archive import restores active app data when the packaged definition is available, compatible, not installed, and matches the archived definition key and version exactly. Name, slug, and dependencies come from the catalog definition; there is no slug override.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/apps/import` | Upload `file` multipart archive and restore an app instance |

Import validates archive size, uncompressed limits, duplicate/path traversal entries, required sections, file metadata and SHA-256 hashes, and exact definition version. Files are written atomically and removed on failure. Memberships and user references map by email; missing users are reported in `unresolved_users`. Core comments, attachments, revisions, anchors, snapshot data, access requests, settings, visibility, and extension ID mappings are remapped to new UUIDs. Search is rebuilt and the import is audited. The web `/apps/import` screen and `polyglav-hub import ARCHIVE.zip --owner USER_EMAIL` use the same service.

## Safe App Uninstall

Uninstall is owner-only (`app.delete`) and separate from archive export. It requires both the exact app slug and an explicit `archive_confirmed: true` acknowledgement. Uninstall runs active cleanup hooks scoped to the app owning package and its module dependency packages, removes kernel app rows including comments, revisions, trash, notifications, settings, access state, files metadata, and search documents, then deletes file blobs after the transaction commits. The package definition remains in the catalog for later install or archive import.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/apps/<app_id>/uninstall` | Validate slug and archive acknowledgement, run cleanup hooks, and remove the installed app |

Missing or mismatched confirmation returns `422 validation_error`. Cleanup hook errors return `502 upstream_error` and roll back. The web General danger zone exposes the same form only to owners.

## Resource Conventions

Planned resource endpoints follow these conventions:

- Plural lowercase path segments such as `/api/v1/apps`, `/api/v1/invitations`, `/api/v1/notifications`.
- UUIDv4 identifiers as opaque strings.
- Timestamps as UTC ISO-8601 strings with timezone information.
- JSON request and response bodies use snake_case field names.
- Validation errors return `422 validation_error` with field details.
- Duplicate keys and state conflicts return `409 conflict`.
- List endpoints support `limit` and `offset` with bounded limits and stable ordering.
- App-scoped resources verify installed app state, membership, role permissions, and app visibility.
- Module and app endpoints are registered through extension runtime conventions so app-scoped routes cannot bypass app checks.
- App creation happens only by installing a packaged app definition or restoring an archive. Name and slug come from the definition.
- Cross-app references carry source and target app identifiers and require access to both apps when resolved.
- Deleting records is soft delete when the module or app supports trash. Regular lists hide deleted rows.
- Secrets are never returned in API responses.

## Core Resource Shape

The shell work package establishes the resource families below. Exact fields live with implementation tests and this document updates as each resource lands.

- Identity: register, login, logout, current session, CSRF token, password change, profile, API tokens, invitations and acceptance.
- Apps: list installed accessible and locked app summaries, show app, update declared description and join policy, join an open installed app, request access to a locked app, memberships, roles, invitations. There are no blank app creation, rename, slug change, or per-app module configuration endpoints.
- Catalog: list package app definitions, dependency versions and constraints, installed state, diagnostics, and install an app definition with at most one instance per definition. Package and module lifecycle operations are hub-level.
- Archive: export an app archive and import an archive to restore an app when its definition is not installed. Import rejects an already installed definition without overwriting data.
- Instance: editable instance settings, hub roles and permissions, users with soft deletion, package and module lifecycle, and deployment configuration summary without secrets.
- Dashboard: effective widgets, available widgets, save layout, reset layout.
- Notifications: list with unread filter and app context, unread count, mark read, mark all read, recent header items.
- Search: app scope, global scope, configured web scope, reindex operations under admin control.
- Trash: list soft-deleted handlers for an app, restore entry, purge entry with confirmation.
- Portability: export app archive download, import archive upload with validation errors.

## Agent Streaming And Chat

Chat turns stream over SSE with JSON event payloads and sequence ids. Event types are `turn.started`, `token`, `thinking`, `tool.started`, `tool.updated`, `tool.finished`, `permission.requested`, `permission.resolved`, `status`, `usage`, `footer`, `error`, `turn.cancelled`, and `turn.finished`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/chat/assistant/turns` | Start an assistant turn with `prompt`, `scope` (`app`, `all`, `web`, `none`), and `app_id` for app scope |
| GET | `/api/v1/chat/assistant/turns/<turn_id>` | Read current turn status and accumulated output |
| GET | `/api/v1/chat/assistant/turns/<turn_id>/events` | Stream SSE events, optional `after` sequence replay |
| POST | `/api/v1/chat/assistant/turns/<turn_id>/cancel` | Cancel one owned running turn |
| POST | `/api/v1/chat/assistant/turns/<turn_id>/decisions/<request_id>` | Allow, deny, or answer a pending permission or ask request |
| GET | `/api/v1/chat/tools?scope=&app_id=` | List hub and app tools visible to the scope |

## App Chat APIs

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/chat/sessions` | List the caller's sessions with optional search |
| POST | `/api/v1/apps/<app_id>/chat/sessions` | Create a session with title, scope, and optional context app |
| GET | `/api/v1/apps/<app_id>/chat/sessions/<session_id>` | Read a session and its turns |
| PATCH | `/api/v1/apps/<app_id>/chat/sessions/<session_id>` | Rename a session |
| DELETE | `/api/v1/apps/<app_id>/chat/sessions/<session_id>` | Soft delete a session into trash |
| POST | `/api/v1/apps/<app_id>/chat/sessions/<session_id>/restore` | Restore a soft deleted session |
| GET | `/api/v1/apps/<app_id>/chat/sessions/<session_id>/export?format=json\|md` | Export a transcript without secrets |
| POST | `/api/v1/apps/<app_id>/chat/sessions/<session_id>/turns` | Start a persisted app chat turn |
| GET | `/api/v1/apps/<app_id>/chat/turns/<turn_id>/events` | Stream app chat turn SSE events |
| POST | `/api/v1/apps/<app_id>/chat/turns/<turn_id>/cancel` | Cancel an app chat turn |
| POST | `/api/v1/apps/<app_id>/chat/turns/<turn_id>/decisions/<request_id>` | Resolve a pending permission or ask request |
| GET | `/api/v1/apps/<app_id>/chat/profile` | Read agent profile metadata and secret configured state |
| PATCH | `/api/v1/apps/<app_id>/chat/profile` | Update agent profile with `app.settings.manage` |
| PUT | `/api/v1/apps/<app_id>/chat/profile/secret` | Store a provider API key outside the database with mode 0600 |
| DELETE | `/api/v1/apps/<app_id>/chat/profile/secret` | Remove stored provider credentials |
| POST | `/api/v1/apps/<app_id>/chat/profile/connect` | Probe a provider, save credentials only on success, and return discovered models |
| POST | `/api/v1/apps/<app_id>/chat/profile/models` | Refresh provider models using stored credentials |
| POST | `/api/v1/apps/<app_id>/chat/profile/test` | Probe the stored profile provider connection |

Assistant app scope requires app access and can use only tools from the current app's package closure. Global scope can address only apps the user can access and rechecks permissions per tool call. Web-only scope exposes no hub or app tools. No-context scope exposes no tools and answers only from model knowledge. Secrets are never returned by APIs or included in exports.


## Conventions For Modules And Apps

- Module and app API blueprints are registered by package entry points with kernel context.
- API responses use `api.responses.success` and `errors.json_error`.
- Services enforce app scope and permissions. Routes do not trust model or client supplied app ids beyond membership resolution.
- Every tenant table query filters by `app_id`.
- New resources add tests for success envelopes, error envelopes, validation, permissions, and cross-app isolation.
- Document changed endpoints and behaviors in this file in the same commit as code changes.


## Block Types and Blocks

Any app declaring the Blocks module can list active block types and read or mutate blocks through app-scoped endpoints; apps without that dependency receive `404 not_found`. Container handlers enforce container existence and access. Mutations and atomic reorders require `content.write`; reads require `content.read`. Unknown or inactive types and containers return `422 validation_error`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/block-types` | List active block types |
| GET | `/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>` | List active blocks in a container |
| POST | `/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>` | Create a block |
| PATCH | `/api/v1/apps/<app_id>/blocks/item/<block_id>` | Update block type, text, or properties |
| DELETE | `/api/v1/apps/<app_id>/blocks/item/<block_id>` | Soft-delete a block |
| POST | `/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>/reorder` | Atomically reorder all active blocks |


## Pages and Page Kinds

Apps declaring the Pages module dependency can manage tree pages and per-app page kinds; other apps receive `404 not_found`. Reads require `content.read`; tree mutations require `content.write`; kind management requires `app.settings.manage`. Page metadata is validated against the selected kind schema. Invalid moves and cycles return `409 conflict`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/apps/<app_id>/pages` | List active pages |
| POST | `/api/v1/apps/<app_id>/pages` | Create a page |
| GET | `/api/v1/apps/<app_id>/pages/<page_id>` | Read a page |
| PATCH | `/api/v1/apps/<app_id>/pages/<page_id>` | Update title, icon, kind, metadata, or parent |
| POST | `/api/v1/apps/<app_id>/pages/<page_id>/move` | Move a page in the tree |
| POST | `/api/v1/apps/<app_id>/pages/reorder` | Reorder sibling pages |
| GET | `/api/v1/apps/<app_id>/page-kinds` | List page kinds |
| POST | `/api/v1/apps/<app_id>/page-kinds` | Create a page kind |
| PATCH | `/api/v1/apps/<app_id>/page-kinds/<kind_key>` | Update a page kind schema |


`GET /api/v1/apps/<app_id>/pages/<page_id>/backlinks` lists active source pages and block ids linking to the target page.


`POST /api/v1/apps/<app_id>/pages/<page_id>/snapshot` records a coalesced page snapshot by default; pass `coalesce: false` for a distinct entry. `GET /api/v1/apps/<app_id>/pages/<page_id>/history` lists page revisions. Core revision restore endpoints apply the registered page handler.


`DELETE /api/v1/apps/<app_id>/pages/<page_id>` soft-deletes the page subtree into app Trash. Restore and purge use the core trash endpoints with the registered `pages.page` handler.


App archives owned by apps using Pages include the active `pages.data` extension payload. Import requires an active matching hook and remaps page and block identifiers in comments, revisions, and file/image block properties. Trash entries remain excluded.


## Databases APIs

All Databases endpoints require the app to declare the `databases` module dependency. Reads require `content.read`; schema, view, record, and delete mutations require `content.write`.

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/api/v1/apps/<app_id>/databases` | List or create databases |
| GET/PATCH/DELETE | `/api/v1/apps/<app_id>/databases/<database_id>` | Read details, update metadata, or move to Trash |
| GET/POST | `/api/v1/apps/<app_id>/databases/<database_id>/attributes` | List or create typed fields |
| PATCH/DELETE | `/api/v1/apps/<app_id>/databases/<database_id>/attributes/<attribute_id>` | Update or remove a field |
| GET/POST | `/api/v1/apps/<app_id>/databases/<database_id>/views` | List or create table/board/calendar/gallery/list views |
| PATCH/DELETE | `/api/v1/apps/<app_id>/databases/<database_id>/views/<view_id>` | Update or remove a view |
| GET/POST | `/api/v1/apps/<app_id>/databases/<database_id>/records` | Query records with a view or filters/sorts, or create a record |
| GET/PATCH/DELETE | `/api/v1/apps/<app_id>/records/<record_id>` | Read, update, or move a record to Trash |
| POST | `/api/v1/apps/<app_id>/records/<record_id>/snapshot` | Capture a revision snapshot |
| GET | `/api/v1/apps/<app_id>/records/<record_id>/history` | List record revisions |
| GET | `/api/v1/apps/<app_id>/databases/<database_id>/export.csv` | Export filtered and sorted records as CSV |
| GET | `/api/v1/apps/<app_id>/databases/page-references` | List accessible target pages for cross-app page fields |

Revision records include `kind` (`minor` for automatic snapshots or `major` for user-marked versions) and an optional `label`. Snapshot endpoints accept `kind` and `label`; major versions are never coalesced. Revision responses include semver-style `version_label` values: automatic minors progress as `1.1`, `1.2`, and marking the current version major changes it to `2.0`, with later automatic versions using `2.1`, `2.2`, and so on. Page and record history screens show version labels, major/minor badges, change summaries, current-version Mark major controls, and icon links to full-page read-only version previews with restore actions.

Record values are validated by field type. Relation values require active records in the configured target database of the same app. Page references require access to both the database app and the target page's app; inaccessible references return `{"unavailable": true}` only. Archive import/export uses the scoped `databases.data` hook.

View configuration accepts `fields` as the ordered visible field list, `field_order` as the ordered full attribute list, `filters`, `sorts`, `open_mode`, and board or calendar settings. A `fields` list containing only the `title` sentinel displays only the fixed title column; an empty `fields` list keeps the default of showing all attributes. `field_order` preserves ordering for fields currently hidden from the view.


## Projects APIs

Projects endpoints require app membership and project access. Reads require project viewer access; mutations require editor access or an app admin role.

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/api/v1/apps/<app_id>/projects/projects` | List accessible projects or create a private project |
| GET/PATCH | `/api/v1/apps/<app_id>/projects/projects/<project_id>` | Read project details or update project metadata |
| GET/POST | `/api/v1/apps/<app_id>/projects/projects/<project_id>/tasks` | List or create project tasks |
| GET/POST | `/api/v1/apps/<app_id>/projects/projects/<project_id>/milestones` | List or create project milestones |
| GET/POST | `/api/v1/apps/<app_id>/projects/projects/<project_id>/protocols` | List or create protocol pages and time ranges |
| GET | `/api/v1/apps/<app_id>/projects/tasks/lookup?project_id=...&q=...` | Search accessible project tasks for a task block |
| POST | `/api/v1/apps/<app_id>/projects/task-blocks` | Link a task block to an existing task or create a task from it |
| PUT | `/api/v1/apps/<app_id>/projects/tasks/<task_id>/status` | Change task status and maintain its closed date |
| GET | `/api/v1/apps/<app_id>/projects/directory` | List people, companies, and locations |
| POST | `/api/v1/apps/<app_id>/projects/people` | Create an internal, group, or external person |
| POST | `/api/v1/apps/<app_id>/projects/companies` | Create a company or organization |
| POST | `/api/v1/apps/<app_id>/projects/locations` | Create a physical or online location |

A block link has kind `reference` or `checklist`. Reference blocks may create a canonical task when no `task_id` is supplied. Repeating the same block link returns the existing link and task. Directory records belong to the app and can be reused across projects; only internal people may link to one hub user.

# Polyglav Integration

Status: implemented in v0.12.0. The Chat module package owns reusable runtime integration, streaming events, the permission broker, the tool bridge, profiles, sessions, and assistant surfaces. The Polyglav app package depends on Chat and supplies the full-page product experience.

## Role

Polyglav is the central agent runtime of Polyglav Hub. It is not an optional sidebar. The kernel owns identity, app context, permissions, audit, and registries. The Chat module owns the adapter boundary and chat data. The Polyglav app owns product composition.

- The embedded runtime is the default and acceptance path.
- The pinned dependency is `polyglav>=0.60,<1`.
- The adapter isolates Polyglav imports from the rest of the kernel.
- The HTTP adapter uses the Polyglav serve API for remote operation and reports reduced capability explicitly.
- The observer event schema v1 is normalized to hub events with sequence ids, safe payloads, and SSE delivery.

## Upstream Verification

The local upstream handoff in `.polyglav/gaps.md` was written against an older 0.58 line. The 0.60 line closes:

- Embedded `Runtime` and `TurnHandle`, event schema v1, sink protocol, and cancellation.
- HTTP streaming turns, SSE replay and heartbeats, per-turn cancellation.
- Permission and ask requests over HTTP with decision endpoints and fail-closed timeout.
- Session CRUD, transcripts, export and import, tree, sub-sessions, and prune.
- Tool listing and execution, role, team, skill, run, sub-agent, and stage events.
- Provider and model configuration, masked keys, probe-before-store, and 0600 credential files.
- Workspace profiles with app-scoped config roots, plugin roots, tokens, per-session locks, and engine pooling.
- Attachments, usage and cost events, memory endpoints, and plugin discovery.

Remaining boundary:

- External tool registration over HTTP is MCP-only by upstream design. Remote Polyglav can use its own tools; hub and app tool bridging over HTTP requires an MCP bridge. Embedded mode is the full tool bridge acceptance path.
- Credentials stay in app-scoped 0600 files outside the database and exports.

## Runtime Configuration

Agent profiles are stored per app without secrets. Fields cover provider, base URL, model, mode, system prompt, temperature, max tokens, reasoning, web search, handoffs, team creation, and handoff/catalog permission policy. The settings form selects a provider from Polyglav provider plugins, shows Base URL only for `openai-compatible`, and hides the Model selector until a provider connection test succeeds. The test button shows a busy spinner while probing; success saves the connection and reveals the Model selector already populated from discovered models. OpenCode providers use their Polyglav provider plugin with a non-empty session id sent as `x-opencode-session`. Hub app chat sessions and assistant conversations map to stable coded Polyglav session names so the provider session id stays bound across turns. Profile defaults are read from Polyglav defaults. Provider API keys are written to a private provider registry under `<DATA_DIR>/secrets/apps/<app_id>/.config/polyglav/providers.json` with mode 0600 and an app-scoped 0700 directory. Hub writes the registry directly in the Polyglav-compatible format, so profile settings and secret storage work without the optional `agent` extra. The embedded runtime uses the same file when Polyglav is installed. The API exposes only whether a key is configured. Exports omit secrets and sessions.

Embedded turns run in an app-scoped workspace under `<DATA_DIR>/agents/<app_id>` with isolated sessions, plugin roots, roles, teams, and skills. Default tool policy disables host filesystem, shell, git, edit, and development tools; read mode is the default. Write-class tool calls require explicit confirmation.

## Assistant Scopes

The floating assistant is available from hub pages and non-Polyglav app pages. Its shell assets are global hub slots so they load regardless of the active app dependency closure. It is hidden inside the Polyglav app, where full-page chat is already available, and on auth routes. Its composer contains compact radio controls for scope:

- **This app** requires app access and pins the trusted app id. Tools are restricted to the active app's package dependency closure. Cross-app access is denied.
- **All apps** starts on hub pages and can use apps the current user can access. Each tool call validates target app membership, visibility, and permissions.
- **Web only** exposes no hub or app tools and includes no app context. Only web tools are allowed when configured.
- **No context** is represented by clearing all radio selections. It exposes no tools or web access and answers only from the model's general knowledge.

Scope is selected per turn and validated server-side. Changing scope clears transient turns and attachments. Assistant turns are transient; full-page chats persist in the Polyglav app.

## Permission Broker And Tool Bridge

Write-class tool calls pause in the permission broker and emit `permission.requested`. The browser shows an Allow or Deny dialog; the decision endpoint resolves the pending request. Ask requests map to the same flow with an answer or deny. Cancellation, timeout, stream end, and disconnect resolve pending requests as denied. Pending decisions are process-local; a restart marks running turns interrupted.

Tool handlers receive trusted kernel context with the current app, user, permissions, request id, and scope. Model-supplied user or app identifiers are never trusted. Tool registry filtering and execution recheck module activation and app access.

## Sessions And Product Surfaces

The Chat module persists sessions and turns with `app_id`, `app_key`, ownership, scope, and soft deletion. Deleted sessions use the trash handler for restore and purge. Session titles and content are indexed by the search indexer; exports produce JSON or Markdown without secrets. App archives include non-secret profile metadata and exclude sessions and credentials.

The Polyglav app provides a session sidebar with search, new chat, rename, export Markdown and JSON, soft delete, and restore; a full-page streaming chat screen with thinking and tool activity, permission dialog, retry, copy, attachments, and cancellation; and an agent settings panel composed into app settings with connection testing and masked secret state.

## Testing Strategy

Tests never call real provider networks. They use fake runners and fake providers to cover event ordering, SSE payloads, cancellation, permission allow/deny/timeout, tool scope isolation, hidden and disabled apps, app-scoped profile validation, 0600 secret files, redaction, archive exclusions, uninstall cleanup, and assistant markup and scope controls.

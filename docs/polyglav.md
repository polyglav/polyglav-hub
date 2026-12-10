# Polyglav Integration

Status: planned integration contract. v0.1.0 adds the project configuration and documentation foundation. The chat and assistant module work package implements the embedded adapter, HTTP fallback, profiles, tool bridge, and streaming UI. The Polyglav app work package ships the full-page chat experience.

## Role

Polyglav is the central agent runtime of Polyglav Hub. It is not an optional chat sidebar. The Chat module package owns reusable runtime integration and assistant surfaces. The Polyglav app package depends on the Chat module and supplies the full product experience. The kernel owns:

- App agent profiles and configuration references.
- Chat sessions and persisted turns through the chat module.
- Streaming events and SSE delivery.
- Interactive permission prompts for write-class tools.
- Per-turn cancellation.
- The tool bridge that exposes kernel, module, and app tools under the current app and user.
- Safe Markdown rendering for assistant output.

The runtime must use hub services and registered tools with explicit kernel context. Model output never supplies trusted app or user identifiers.

## Integration Modes

### Embedded Runtime

Embedded mode is the default and acceptance path. The adapter runs the Polyglav engine in process inside a dedicated integration boundary.

Expected behavior:

- Construct provider and registry objects from app-scoped profile data and 0600 secret files.
- Register hub and app tools with the runtime plugin or tool registry adapter.
- Stream tokens, thinking, tool activity, status, usage, and errors through a custom UI sink.
- Hold write-class tool calls in a pending permission broker until the browser grants or denies them.
- Wrap provider streaming with a cancellation token so stopping a turn is prompt and isolated.
- Keep Polyglav private classes and methods isolated in one adapter module with pinned version constraints and integration tests using fake providers.
- Use app-scoped working directories, roles, teams, skills, and session directories.
- Use `sub_ui` event forwarding so sub-agent handoffs can be surfaced with role, depth, and sub-session ids.

The adapter must not import Polyglav internals across the rest of the kernel. Domain turn services interact through a small runtime interface and normalized event objects so future upstream embed APIs or an alternative provider bridge can be substituted.

### HTTP Fallback

A remote Polyglav server can be configured as a reduced fallback mode. Its contract is limited to completed turns, health, version, and global cancel. It does not provide:

- Token streaming.
- Structured thinking and tool events.
- Interactive permission prompts.
- Per-turn cancellation.
- Tool registry execution.
- Provider and model configuration API.
- Session transcript CRUD.
- Team or sub-agent events.

The UI and documentation must clearly state these limitations when HTTP mode is selected. The acceptance path always uses embedded mode.

## Configuration And Secrets

Agent profiles store non-secret configuration per app:

- Provider key and base URL.
- Model id.
- Mode and default permission mode.
- System prompt.
- Web search toggle.
- Enabled roles, teams, and skills.
- Tool allow and deny policy.
- Handoff and catalog permission policy.

Provider API keys and credentials live in app-scoped secret files with mode 0600 outside the database and exports. APIs return only whether a secret is configured, never the value. Updating a secret writes atomically and never logs the value. Deleting an app removes its secret directory during permanent purge.

The default profile is conservative:

- Read mode by default.
- Host filesystem, shell, git, edit, and development tools disabled by default.
- Write-class hub and app tools require explicit confirmation.
- Handoff and catalog permissions restricted unless an app administrator enables them.
- Web search disabled unless configured and enabled.

## Streaming Event Contract

The chat module defines normalized turn events. The browser consumes them over SSE.

Planned event types:

- `turn.started` with turn id and session id.
- `token` with text delta for assistant content.
- `thinking` with text delta for reasoning content when available.
- `tool.started` with tool name, call id, and safe arguments summary.
- `tool.updated` with progress or status text.
- `tool.finished` with call id, status, and safe result summary.
- `permission.requested` with request id, tool name, and user-facing question.
- `permission.resolved` with request id and decision.
- `status` with transient phase text such as thinking, running tool, or streaming.
- `usage` or `footer` with token counts and timing when available.
- `error` with code, message, and retryable flag.
- `turn.cancelled` with turn id.
- `turn.finished` with turn id and final status.

SSE payloads are JSON. The stream sends keepalive comments during long provider waits. Events are persisted with the turn or reconstructed from stored turns so reloads and reconnects show the transcript.

## Permission Broker

Write-class tool calls invoke a pending permission broker:

1. The runtime pauses the tool call and creates a pending request with request id, app id, user id, turn id, tool name, schema summary, and user-facing question.
2. The server emits `permission.requested` on the turn stream.
3. The browser shows a modal dialog with Allow and Deny actions and accessible labeling.
4. The browser posts the decision to the app-scoped decision endpoint with CSRF protection.
5. The broker resumes the runtime with allow or deny. Denied tools return a clear denial result to the model.
6. Cancellation, timeout, stream disconnect policy, or turn interruption resolves pending prompts as denied and removes them from memory.

Pending prompts are process-local like active turns. A restart interrupts running turns and shows them as interrupted on reload.

## Tool Bridge

Kernel, module, and app tools register with the kernel registry.

- Each tool declares a key, title, description, JSON-compatible parameter schema, permission requirements, and whether it is write-class.
- Tool handlers receive a kernel context with connection, app id, user id, permissions, request id, and safe helper services.
- Permissions are checked at execution time against the current app membership and role. The model cannot choose another app or user.
- Tools return plain values or safe text. Binary content uses file references through kernel file service.
- Errors return structured tool errors instead of crashing a turn.
- Tool registration respects module enablement and app instance state. Disabled modules or apps expose no tools.
- Tests use fake tool handlers to prove context, permission denial, confirmation flow, and cancellation behavior without network providers.

## Sessions And Transcripts

The chat module stores chat sessions and turns in app-scoped tables owned by the chat module or app with `app_id` and `app_key`.

- Sessions belong to an app and a user or shared visibility policy defined by the chat app.
- Renaming, searching, exporting, soft delete, and restore are session operations.
- Turns store prompt, safe assistant content, thinking content when retained, tool activity summaries, status, error details, timestamps, and usage counts.
- Export writes a portable transcript document without secrets or provider credentials.
- Search indexes session titles and content through registered indexers.
- App archives include chat configuration without secrets, sessions, tokens, or notifications by default.

## Plugin Profile

The embedded integration loads Polyglav through a hub plugin manager or equivalent configuration surface with app-scoped roots.

- Disable host filesystem, shell, git, edit, and development tools by default.
- Keep provider credentials in 0600 files.
- Keep global plugin state separate per app where Polyglav supports it.
- Pin a tested Polyglav version range in project extras and integration tests.
- Document every private API dependency and workaround in the local upstream gap handoff at `.polyglav/gaps.md`. That file is ignored and never committed.

## Upstream Gaps

Polyglav Hub tracks known upstream gaps locally in `.polyglav/gaps.md` with current state, hub requirement, impact, workaround, proposed upstream change, and priority. Known gap themes include:

- SSE streaming and structured thinking or tool events over HTTP.
- Interactive confirm and ask decisions over HTTP.
- Per-turn cancellation and turn ids.
- Session transcript CRUD over HTTP.
- Tool registry execution over HTTP.
- Provider and credential configuration API with app scoping.
- Configurable plugin roots and app-scoped plugin configuration.
- Role, team, catalog, and sub-agent event APIs.
- Team run status and stage history.
- Embeddable API and sink contract stability.
- Multi-tenant concurrency in remote server mode.

The embedded adapter is the workaround for turn streaming, structured events, permission prompts, cancellation, and tool execution until upstream contracts close these gaps. The HTTP fallback remains intentionally reduced and is documented as such.

## Testing Strategy

Integration tests must not call real provider networks.

- Use a fake provider stream that emits tokens, thinking chunks, tool calls, tool results, errors, slow chunks, and cancellation points.
- Use a fake Polyglav HTTP server for fallback tests covering health, version, completed turn, cancel, and error mapping.
- Test SSE event ordering, JSON payload shape, keepalive behavior where practical, reconnect transcript rendering, and cancellation.
- Test permission allow, deny, cancel, timeout, and disconnect behavior.
- Test tool bridge context, write confirmation classification, permission checks, cross-app isolation, disabled module behavior, and secret redaction.
- Test secret file permissions and response redaction.
- Test safe Markdown rendering against script tags, event handler attributes, javascript URLs, raw HTML, and malformed input.
- Keep provider adapter assumptions covered by integration tests pinned to the supported Polyglav version range.

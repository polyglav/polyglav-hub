# Polyglav Hub

Polyglav Hub is a self-hosted, app-agnostic application platform with Polyglav as its central agent runtime. The kernel provides identity, apps, access, settings, notifications, search, files, comments, revisions, trash, an API, and a monochrome UI shell. Shared capabilities live in modules. Domain products are installed as apps that depend on modules.

Status: v0.12.0 in progress on top of v0.11.0. The hub includes the platform foundation, identity and app access, hub-wide RBAC roles and user management, extension runtime and catalog, monochrome shell, core service modules, Blocks and Pages modules and Pages app, Databases module and app, the installable Chat module with an embedded Polyglav runtime adapter, event schema, permission broker, tool bridge, app-scoped profiles and secrets, sessions, app-aware assistant scopes and settings, tabbed hub settings with role and user editors and soft deletion, top-right toasts, and the installable Polyglav app with full-page chat, session sidebar and archive cleanup. Verification and acceptance evidence for v0.12.0 remain open.

## Documentation

- [VISION.md](VISION.md): product vision and future app sketches.
- [AGENTS.md](AGENTS.md): project guide for implementation sessions.
- [PLAN.md](PLAN.md): ordered work packages.
- [TODO.md](TODO.md): atomic open tasks.
- [CHANGELOG.md](CHANGELOG.md): version history.
- [INSTALL.md](INSTALL.md): install, configuration, and deployment.
- [docs/architecture.md](docs/architecture.md): kernel, modules, packages, apps, and data rules.
- [docs/modules.md](docs/modules.md): module and app author contracts.
- [docs/api.md](docs/api.md): API envelopes, auth, errors, and endpoints.
- [docs/ui.md](docs/ui.md): design system, shell, screens, and accessibility.
- [docs/polyglav.md](docs/polyglav.md): agent runtime integration.
- [docs/operations.md](docs/operations.md): deployment, security, testing, and troubleshooting.

## License

MIT. See [LICENSE](LICENSE).

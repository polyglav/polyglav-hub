# Polyglav Hub

Polyglav Hub is a self-hosted, app-agnostic application platform with Polyglav as its central agent runtime. The kernel provides identity, apps, access, settings, notifications, search, files, comments, revisions, trash, an API, and a monochrome UI shell. Shared capabilities live in modules. Domain products are installed as apps that depend on modules.

Status: v0.3.0 complete. The hub includes identity and app access, separately versioned extension packages, distribution discovery, a persisted dependency graph with update diagnostics, namespaced migrations, package and module lifecycle safeguards, runtime registries, static assets and guarded routes, definition-driven app installation, declared settings, app visibility and enablement, and app package diagnostics through `/api/v1`. The monochrome browser shell and screens arrive in the next work package.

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

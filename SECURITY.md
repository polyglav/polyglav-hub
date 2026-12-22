# Security

Polyglav Hub is a self-hosted application platform. It stores identity, app data, comments, files, notifications, API tokens, and app-scoped agent credentials on the operator's host.

## Reporting vulnerabilities

Please report security issues privately instead of opening a public issue.

Open a private security advisory on GitHub or contact the maintainer through the GitHub profile at https://github.com/polyglav. Include:

- Affected version and deployment details.
- Steps to reproduce.
- Impact description.
- Suggested fix, if any.

## Scope

- **Network exposure** - the hub binds `127.0.0.1:8080` by default. Keep it loopback-only and expose it through a reverse proxy with TLS. Set `TRUST_PROXY_HEADERS=true` only behind a trusted proxy. Enable `SESSION_COOKIE_SECURE` and `PREFER_SECURE_URLS` behind HTTPS.
- **Authentication** - cookie sessions use CSRF protection for writes. Bearer tokens are for automation and should be scoped and rotated. Login and registration are rate limited. The first registered account receives administrator access; disable open registration once initial accounts exist.
- **Secrets** - app-scoped provider credentials are stored in `0600` files under the data directory and are never returned by the API or included in app archives. Never commit `config.toml`, data directories, or secret files.
- **Trusted packages** - packages are trusted Python code installed by deployment or CLI. Browser uploads are never executed. Install only packages you trust and review package source before installing.
- **Agent runtime** - the default profile uses read mode and disables host filesystem, shell, git, edit, and development tools. Permission decisions are fail-closed. Keep `handoff_permission` and `catalog_permission` conservative by default.
- **Uploads and archives** - uploads are validated for path, size, and content type. App archives exclude secrets and sessions. Validate archive source and destination before importing.
- **Dependencies** - Flask and the optional Polyglav runtime are external dependencies. Report vulnerabilities in those projects to their respective maintainers when the issue is upstream.

## Safe deployment checklist

- Generate a long random `secret_key` for any shared deployment.
- Keep the hub port closed in the firewall and expose only the reverse proxy.
- Use HTTPS and secure cookies in production.
- Back up the database and data directory, including WAL files for live SQLite copies.
- Review the audit log after administrative or security-sensitive changes.
- Keep the host and Python environment patched.

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="polyglav-hub",
        description="Self-hosted app platform with Polyglav as the agent runtime",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    serve = subparsers.add_parser("serve", help="Run the web application")
    serve.add_argument("--host", default=None, help="Bind host")
    serve.add_argument("--port", type=int, default=None, help="Bind port")
    serve.add_argument("--debug", action="store_true", help="Enable debug mode")
    serve.add_argument("--config", default=None, help="Path to a TOML configuration file")

    db = subparsers.add_parser("db", help="Manage the database")
    db.add_argument("--config", default=None, help="Path to a TOML configuration file")
    db.add_argument("--database", default=None, help="Database path")
    db_subparsers = db.add_subparsers(dest="db_command")
    db_subparsers.add_parser("upgrade", help="Apply pending migrations")
    db_subparsers.add_parser("status", help="Show migration status")

    packages = subparsers.add_parser("packages", help="Manage extension packages")
    packages.add_argument("--config", default=None, help="Path to a TOML configuration file")
    packages_subparsers = packages.add_subparsers(dest="packages_command")
    packages_subparsers.add_parser(
        "sync",
        help="Discover packages, sync the catalog, and apply package migrations",
    )

    search = subparsers.add_parser("search", help="Manage search indexes")
    search.add_argument("--config", default=None, help="Path to a TOML configuration file")
    search_subparsers = search.add_subparsers(dest="search_command")
    reindex = search_subparsers.add_parser("reindex", help="Rebuild search documents")
    reindex.add_argument("--app", default=None, help="App id")

    trash = subparsers.add_parser("trash", help="Manage deleted items")
    trash.add_argument("--config", default=None, help="Path to a TOML configuration file")
    trash_subparsers = trash.add_subparsers(dest="trash_command")
    purge = trash_subparsers.add_parser("purge", help="Permanently remove deleted items")
    purge.add_argument("--app", required=True, help="App id")
    purge.add_argument("--yes", action="store_true", help="Confirm permanent deletion")

    export = subparsers.add_parser("export", help="Export an app archive")
    export.add_argument("--app", required=True, help="App id")
    export.add_argument("--out", required=True, help="Archive path or - for stdout")
    export.add_argument("--config", default=None, help="Path to a TOML configuration file")

    import_archive = subparsers.add_parser("import", help="Import an app archive")
    import_archive.add_argument("archive", help="Path to an app archive")
    import_archive.add_argument("--owner", required=True, help="Email of the owner user")
    import_archive.add_argument("--config", default=None, help="Path to a TOML configuration file")
    return parser


def _serve(args: argparse.Namespace) -> int:
    from .app import create_app
    from .config import load_config

    config: dict[str, Any] = load_config(args.config)
    if args.host is not None:
        config["HOST"] = args.host
    if args.port is not None:
        config["PORT"] = args.port
    if args.debug:
        config["DEBUG"] = True
    app = create_app(config)
    app.run(
        host=str(app.config["HOST"]),
        port=int(app.config["PORT"]),
        debug=bool(app.config["DEBUG"]),
        use_reloader=False,
    )
    return 0


def _db(args: argparse.Namespace) -> int:
    from .config import load_config
    from .db import connect
    from .migrations import apply_migrations, migration_status

    config: dict[str, Any] = load_config(args.config)
    database = str(args.database or config["DATABASE"])
    if args.db_command is None:
        print("Usage: polyglav-hub db {upgrade,status}")
        return 0
    connection = connect(database)
    try:
        if args.db_command == "upgrade":
            applied = apply_migrations(connection)
            if applied:
                print(f"Applied {len(applied)} migration(s)")
                for version in applied:
                    print(f"  {version}")
            else:
                print("Database is up to date")
            return 0
        status = migration_status(connection)
        print(f"Applied: {len(status.applied)}")
        for version in status.applied:
            print(f"  {version}")
        print(f"Pending: {len(status.pending)}")
        for version in status.pending:
            print(f"  {version}")
        if status.mismatches:
            print(f"Mismatches: {len(status.mismatches)}")
            for version in status.mismatches:
                print(f"  {version}")
        return 0
    finally:
        connection.close()


def _packages(args: argparse.Namespace) -> int:
    from . import __version__
    from .config import load_config
    from .db import connect
    from .extensions.sync import sync_catalog
    from .migrations import apply_migrations

    config: dict[str, Any] = load_config(args.config)
    if args.packages_command is None:
        print("Usage: polyglav-hub packages sync")
        return 0
    connection = connect(str(config["DATABASE"]))
    try:
        apply_migrations(connection)
        result = sync_catalog(
            connection,
            list(config.get("PACKAGES_DIRS") or []),
            kernel_version=__version__,
        )
        print(f"Synced {len(result['packages'])} package(s)")
        for key in result["packages"]:
            print(f"  {key}")
        if result["migrations"]:
            print("Applied package migrations:")
            for owner, versions in result["migrations"].items():
                for version in versions:
                    print(f"  {owner}: {version}")
        for error in result["errors"]:
            print(f"  error: {error['code']}: {error['message']}")
        return 1 if result["errors"] else 0
    finally:
        connection.close()


def _search(args: argparse.Namespace) -> int:
    from .config import load_config
    from .db import connect, transaction
    from .migrations import apply_migrations
    from .domain.search import reindex_app

    config = load_config(args.config)
    if args.search_command is None:
        print("Usage: polyglav-hub search reindex [--app APP_ID]")
        return 0
    connection = connect(str(config["DATABASE"]))
    try:
        apply_migrations(connection)
        rows = connection.execute(
            "SELECT id, slug FROM apps WHERE disabled_at IS NULL ORDER BY id"
        ).fetchall()
        if args.app:
            rows = [row for row in rows if row["id"] == args.app]
        for row in rows:
            with transaction(connection):
                count = reindex_app(connection, row["id"])
            print(f"{row['slug']}: {count} document(s)")
        return 0
    finally:
        connection.close()


def _trash(args: argparse.Namespace) -> int:
    from .app import create_app
    from .config import load_config
    from .db import connect, transaction
    from .domain.trash import list_trash, purge_trash
    from .migrations import apply_migrations

    if args.trash_command is None:
        print("Usage: polyglav-hub trash purge --app APP_ID --yes")
        return 0
    if not args.yes:
        print("Pass --yes to confirm permanent purge")
        return 1
    config = load_config(args.config)
    connection = connect(str(config["DATABASE"]))
    try:
        apply_migrations(connection)
    finally:
        connection.close()
    application = create_app(config)
    with application.app_context():
        from .db import get_db

        connection = get_db()
        entries = list_trash(connection, args.app, limit=200)
        for entry in entries:
            with transaction(connection):
                purge_trash(connection, args.app, entry["id"])
        print(f"Purged {len(entries)} item(s)")
    return 0


def _export(args: argparse.Namespace) -> int:
    from .config import load_config
    from .db import connect
    from .domain.portability import export_app_archive
    from .migrations import apply_migrations

    config = load_config(args.config)
    connection = connect(str(config["DATABASE"]))
    try:
        apply_migrations(connection)
    finally:
        connection.close()
    from .app import create_app

    application = create_app(config)
    with application.app_context():
        from .db import get_db

        archive = export_app_archive(get_db(), args.app, data_dir=config["DATA_DIR"])
    if args.out == "-":
        import sys

        sys.stdout.buffer.write(archive)
    else:
        Path(args.out).write_bytes(archive)
        print(f"Exported archive to {args.out}")
    return 0


def _import(args: argparse.Namespace) -> int:
    from .app import create_app
    from .config import load_config
    from .db import connect, transaction
    from .domain.portability import import_app_archive
    from .domain.users import get_user_by_email
    from .migrations import apply_migrations

    config = load_config(args.config)
    connection = connect(str(config["DATABASE"]))
    try:
        apply_migrations(connection)
    finally:
        connection.close()
    application = create_app(config)
    with application.app_context():
        from .db import get_db
        from .errors import ApiError

        connection = get_db()
        owner = get_user_by_email(connection, args.owner)
        if owner is None:
            print("Owner user not found")
            return 1
        archive = Path(args.archive).read_bytes()
        try:
            with transaction(connection):
                result = import_app_archive(
                    connection,
                    archive,
                    owner_id=owner["id"],
                    data_dir=config["DATA_DIR"],
                )
        except ApiError as error:
            print(f"Import failed: {error.message}")
            return 1
        print(f"Imported {result['app']['slug']}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "serve":
        return _serve(args)
    if args.command == "db":
        return _db(args)
    if args.command == "packages":
        return _packages(args)
    if args.command == "search":
        return _search(args)
    if args.command == "trash":
        return _trash(args)
    if args.command == "export":
        return _export(args)
    if args.command == "import":
        return _import(args)
    return 2

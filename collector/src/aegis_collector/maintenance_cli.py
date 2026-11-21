"""Host-only maintenance commands. The HTTP API does not execute these operations."""

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path
from uuid import UUID

from .storage import StorageError
from .storage.backup import ARCHIVE_NAME, check_backup, create_backup, restore_backup
from .storage.maintenance import MaintenanceError, apply_retention, inspect_storage, preview_retention, retention_history


def _day(value):
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("use a UTC date in YYYY-MM-DD format")


def _operation(value):
    try:
        return UUID(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("use the ID returned by retention-preview") from error


def add_commands(subcommands):
    parser = subcommands.add_parser("maintenance", help="inspect, retain, back up or restore local data")
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("status", help="check configuration, schema and storage without writing")
    preview = commands.add_parser("retention-preview", help="preview the next batch of old traces")
    preview.add_argument("--before", required=True, type=_day, help="UTC midnight of YYYY-MM-DD")
    preview.add_argument("--limit", type=int, default=100, help="maximum traces to select (1–500)")
    apply = commands.add_parser("retention-apply", help="delete the exact batch selected by a preview")
    apply.add_argument("--confirm", required=True, type=_operation, help="preview ID for this database and schema")
    history = commands.add_parser("retention-history", help="list recent committed retention receipts")
    history.add_argument("--limit", type=int, default=20, help="maximum receipts to show (1–100)")
    backup = commands.add_parser("backup", help="write a data-only archive in a new directory")
    backup.add_argument("--output", required=True, type=Path)
    check = commands.add_parser("backup-check", help="verify the archive without connecting to PostgreSQL")
    check.add_argument("archive", type=Path)
    restore = commands.add_parser("restore", help="build a read-only recovery copy from a backup")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--confirm-database", required=True, help="exact empty aegis_recovery_* database name")


def execute(args, configured_store, configured_app) -> int:
    operation = args.operation
    try:
        if operation == "backup-check":
            report = {"status": "verified", **check_backup(args.archive)}
        elif operation == "restore":
            destination = os.environ.get("AEGIS_RESTORE_DATABASE_URL")
            if not destination:
                raise MaintenanceError("restore_database_not_configured")
            report = {"status": "recovery_read_only", **restore_backup(
                args.archive, destination, args.confirm_database)}
        else:
            store = configured_store()
            if operation == "status":
                configured_app(store)
                report = inspect_storage(store, identify=True)
                token = os.environ.get("AEGIS_API_TOKEN")
                report["query_auth"] = ("development_default" if token == "aegis-local-dev"
                                        else "configured" if token else "not_configured")
            elif operation == "retention-preview":
                report = preview_retention(store, args.before, args.limit)
            elif operation == "retention-apply":
                report = apply_retention(store, args.confirm)
            elif operation == "retention-history":
                report = {"status": "ok", "items": retention_history(store, args.limit)}
            else:
                report = {"status": "backed_up", "archive": ARCHIVE_NAME, **create_backup(store, args.output)}
    except MaintenanceError as error:
        report = {"status": "failed", "error": str(error)}
    except (StorageError, OSError, ValueError) as error:
        code = ("database_operation_failed" if isinstance(error, StorageError)
                else "file_operation_failed" if isinstance(error, OSError) else "invalid_configuration")
        report = {"status": "failed", "error": code}
    print(json.dumps(report, default=str, indent=2))
    if operation == "status" and report["status"] not in {"ready", "recovery_read_only"}:
        return 1
    return int(report["status"] == "failed")

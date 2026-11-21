"""Aegis data-only PostgreSQL snapshots and sealed recovery copies."""

import hashlib
import json
import os
import re
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from uuid import UUID

from psycopg import sql
from psycopg.errors import InsufficientPrivilege

from .maintenance import MaintenanceError, require_live
from .postgres import SCHEMA_VERSIONS, PostgresSpanStore, StorageError

FORMAT = "aegis-postgres-copy.v1"
ARCHIVE_NAME = "backup.aegis.zip"
TABLES = ("spans", "approvals", "reviewed_actions", "action_reconciliations", "retention_runs")
RECOVERY_DATABASE = re.compile(r"aegis_recovery_[a-z0-9_]{1,47}")
MAX_BYTES = 2 * 1024**3
MANIFEST_BYTES = 8192
CHUNK = 1024 * 1024
ZIP_ERRORS = (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, ValueError, zlib.error)


def _copy_settings(connection):
    connection.execute("SET LOCAL statement_timeout = '120s'")
    connection.execute("SET LOCAL DateStyle = 'ISO, YMD'")


def _dump_table(connection, store, name, archive, remaining):
    table = store.relation(name)
    if name == "retention_runs":
        table = sql.SQL("(SELECT * FROM {} WHERE applied_at IS NOT NULL)").format(table)
    query = sql.SQL("COPY {} TO STDOUT WITH (FORMAT text, ENCODING 'UTF8')").format(table)
    digest = hashlib.sha256()
    size = rows = 0
    with archive.open(name + ".copy", "w", force_zip64=True) as output:
        with connection.cursor().copy(query) as copy:
            for block in copy:
                block = bytes(block)
                size += len(block)
                if size > remaining:
                    raise MaintenanceError("backup_size_limit")
                rows += block.count(b"\n")
                digest.update(block)
                output.write(block)
    return {"bytes": size, "rows": rows, "sha256": digest.hexdigest()}


def create_backup(store: PostgresSpanStore, directory: Path) -> dict:
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        raise MaintenanceError("output_exists") from None
    partial = directory / (ARCHIVE_NAME + ".part")
    try:
        with partial.open("xb") as stream:
            with store.connection(readonly=True) as connection, zipfile.ZipFile(
                stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3,
            ) as archive:
                _copy_settings(connection)
                state = require_live(store, connection)
                created = connection.execute("SELECT transaction_timestamp() AS started").fetchone()["started"]
                manifest = {
                    "format": FORMAT, "schema": store.schema, "versions": list(SCHEMA_VERSIONS),
                    "source_workspace": str(state["workspace_id"]), "created_at": created.isoformat(),
                    "tables": {},
                }
                remaining = MAX_BYTES
                for name in TABLES:
                    entry = _dump_table(connection, store, name, archive, remaining)
                    remaining -= entry["bytes"]
                    manifest["tables"][name] = entry
                archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
            stream.flush()
            os.fsync(stream.fileno())
        partial.rename(directory / ARCHIVE_NAME)
        return manifest
    finally:
        partial.unlink(missing_ok=True)


def _read_manifest(archive):
    expected = {"manifest.json", *(name + ".copy" for name in TABLES)}
    names = archive.namelist()
    if len(names) != len(expected) or set(names) != expected:
        raise MaintenanceError("invalid_archive")
    with archive.open("manifest.json") as source:
        data = source.read(MANIFEST_BYTES + 1)
    if len(data) > MANIFEST_BYTES:
        raise MaintenanceError("invalid_archive")
    try:
        manifest = json.loads(data)
        if not isinstance(manifest, dict) or set(manifest) != {
            "format", "versions", "schema", "source_workspace", "created_at", "tables",
        }:
            raise ValueError
        if manifest["format"] != FORMAT or manifest["versions"] != list(SCHEMA_VERSIONS):
            raise MaintenanceError("unsupported_archive_version")
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", manifest["schema"])
                or str(UUID(manifest["source_workspace"])) != manifest["source_workspace"]
                or datetime.fromisoformat(manifest["created_at"]).utcoffset() is None
                or any(type(value) is not int for value in manifest["versions"])):
            raise ValueError
        tables = manifest["tables"]
        if not isinstance(tables, dict) or set(tables) != set(TABLES):
            raise ValueError
        total = 0
        for name, entry in tables.items():
            if not isinstance(entry, dict) or set(entry) != {"bytes", "rows", "sha256"}:
                raise ValueError
            size, rows = entry["bytes"], entry["rows"]
            if (type(size) is not int or type(rows) is not int or not 0 <= rows <= size
                    or size != archive.getinfo(name + ".copy").file_size
                    or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
                raise ValueError
            total += size
        if total > MAX_BYTES:
            raise MaintenanceError("backup_size_limit")
    except (KeyError, TypeError, ValueError, RecursionError):
        raise MaintenanceError("invalid_archive") from None
    return manifest


def _verified_blocks(archive, name, entry):
    digest = hashlib.sha256()
    size = rows = 0
    with archive.open(name + ".copy") as source:
        while block := source.read(CHUNK):
            size += len(block)
            if size > entry["bytes"]:
                raise MaintenanceError("archive_integrity")
            digest.update(block)
            rows += block.count(b"\n")
            yield block
    if (size, rows, digest.hexdigest()) != (entry["bytes"], entry["rows"], entry["sha256"]):
        raise MaintenanceError("archive_integrity")


def check_backup(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _read_manifest(archive)
            for name in TABLES:
                for _ in _verified_blocks(archive, name, manifest["tables"][name]):
                    pass
            return manifest
    except MaintenanceError:
        raise
    except ZIP_ERRORS:
        raise MaintenanceError("invalid_archive") from None


def _check_target(connection, store, confirmed_database):
    target = connection.execute("SELECT current_database() AS name").fetchone()["name"]
    if not RECOVERY_DATABASE.fullmatch(target) or target != confirmed_database:
        raise MaintenanceError("wrong_recovery_database")
    if not connection.execute(
        "SELECT pg_try_advisory_xact_lock(hashtext('aegis-recovery')) "
        "AND pg_try_advisory_xact_lock(hashtext(%s)) AS locked", (store.migration_lock,),
    ).fetchone()["locked"]:
        raise MaintenanceError("database_busy")
    occupied = connection.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_namespace WHERE nspname NOT IN ('information_schema', 'public')
                AND NOT starts_with(nspname, 'pg_')
        ) OR EXISTS (
            SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace
        ) OR EXISTS (
            SELECT 1 FROM pg_proc WHERE pronamespace = 'public'::regnamespace
        ) AS occupied
    """).fetchone()
    if occupied["occupied"]:
        raise MaintenanceError("recovery_database_not_empty")


def _seal_recovery(connection, store):
    state = store.relation("maintenance_state")
    restored = connection.execute(sql.SQL(
        "UPDATE {} SET restored_at = clock_timestamp() RETURNING restored_at",
    ).format(state)).fetchone()["restored_at"]
    function = store.relation("reject_recovery_write")
    connection.execute(sql.SQL("""
        CREATE FUNCTION {}() RETURNS trigger LANGUAGE plpgsql SET search_path TO pg_catalog AS $aegis$
        BEGIN
            RAISE EXCEPTION 'Aegis recovery copy is read-only' USING ERRCODE = '25006';
        END;
        $aegis$
    """).format(function))
    for name in (*TABLES, "schema_version", "maintenance_state"):
        table = store.relation(name)
        connection.execute(sql.SQL("""
            CREATE TRIGGER aegis_recovery_read_only BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {}
            FOR EACH STATEMENT EXECUTE FUNCTION {}()
        """).format(table, function))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ALWAYS TRIGGER aegis_recovery_read_only").format(table))
    return restored


def restore_backup(path: Path, database_url: str, confirmed_database: str) -> dict:
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _read_manifest(archive)
            store = PostgresSpanStore(database_url, manifest["schema"])
            with store.connection() as connection:
                _copy_settings(connection)
                connection.execute("SET LOCAL lock_timeout = '3s'")
                try:
                    _check_target(connection, store, confirmed_database)
                    store.apply_migrations(connection)
                    for name in TABLES:
                        table = store.relation(name)
                        entry = manifest["tables"][name]
                        query = sql.SQL("COPY {} FROM STDIN WITH (FORMAT text, ENCODING 'UTF8')").format(table)
                        with connection.cursor().copy(query) as copy:
                            for block in _verified_blocks(archive, name, entry):
                                copy.write(block)
                        count = connection.execute(sql.SQL("SELECT count(*) AS total FROM {}").format(table)).fetchone()
                        if count["total"] != entry["rows"]:
                            raise MaintenanceError("archive_integrity")
                    restored_at = _seal_recovery(connection, store)
                except InsufficientPrivilege:
                    raise MaintenanceError("permission_denied") from None
            return {"database": confirmed_database, "schema": store.schema, "restored_at": restored_at,
                    "rows": {name: entry["rows"] for name, entry in manifest["tables"].items()}}
    except (MaintenanceError, StorageError):
        raise
    except ZIP_ERRORS:
        raise MaintenanceError("invalid_archive") from None

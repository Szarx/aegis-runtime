"""Local storage inspection and explicitly confirmed trace retention."""

import hashlib
import json
from datetime import date, datetime, time, timezone
from uuid import UUID, uuid4

from psycopg import sql
from psycopg.errors import InsufficientPrivilege, LockNotAvailable

from .postgres import SCHEMA_VERSIONS, PostgresSpanStore, StorageError

MAX_TRACES = 500
MAX_SPANS = 10_000


class MaintenanceError(RuntimeError):
    """A fixed diagnostic code safe to surface in CLI output."""


def require_current(store, connection):
    if store.versions(connection) != SCHEMA_VERSIONS:
        raise MaintenanceError("schema_not_current")
    row = connection.execute(sql.SQL("SELECT workspace_id, restored_at FROM {}").format(
        store.relation("maintenance_state"))).fetchone()
    if row is None:
        raise MaintenanceError("schema_incomplete")
    return row


def require_live(store, connection):
    state = require_current(store, connection)
    if state["restored_at"] is not None:
        raise MaintenanceError("recovery_read_only")
    return state


def _recent_runs(store, connection, limit):
    return connection.execute(sql.SQL("""
        SELECT id, cutoff, trace_count, span_count, applied_at
        FROM {} WHERE applied_at IS NOT NULL ORDER BY applied_at DESC, id DESC LIMIT %s
    """).format(store.relation("retention_runs")), (limit,)).fetchall()


def retention_history(store: PostgresSpanStore, limit: int) -> list[dict]:
    if not 1 <= limit <= 100:
        raise MaintenanceError("invalid_history_limit")
    with store.connection(readonly=True) as connection:
        require_current(store, connection)
        return _recent_runs(store, connection, limit)


def inspect_storage(store: PostgresSpanStore, *, identify=False) -> dict:
    result = {
        "status": "database_unavailable", "expected_versions": SCHEMA_VERSIONS,
        "applied_versions": (), "span_storage_bytes": None,
        "oldest_received_at": None, "restored_at": None, "last_retention": None,
    }
    try:
        with store.connection(readonly=True) as connection:
            if identify:
                identity = connection.execute(
                    "SELECT current_database() AS database, current_setting('server_version_num')::integer AS server_version"
                ).fetchone()
                result.update(identity, schema=store.schema)
            versions = store.versions(connection)
            result["applied_versions"] = versions
            if not versions:
                result["status"] = "uninitialized"
            elif versions != SCHEMA_VERSIONS[:len(versions)]:
                result["status"] = "unsupported_schema"
            elif versions != SCHEMA_VERSIONS:
                result["status"] = "migration_required"
            else:
                state = require_current(store, connection)
                span_table = store.relation("spans")
                metrics = connection.execute(sql.SQL("""
                    SELECT pg_total_relation_size(%s::regclass) AS span_storage_bytes,
                    (SELECT received_at FROM {} ORDER BY received_at LIMIT 1) AS oldest_received_at
                """).format(span_table), (span_table.as_string(connection),)).fetchone()
                recent = _recent_runs(store, connection, 1)
                result.update(metrics, restored_at=state["restored_at"], last_retention=recent[0] if recent else None,
                              status="recovery_read_only" if state["restored_at"] else "ready")
                if identify:
                    result["workspace_id"] = state["workspace_id"]
    except MaintenanceError:
        result["status"] = "schema_incomplete"
    except StorageError:
        result["status"] = "database_unavailable"
    return result


def _retention_scope(store, connection, cutoff, trace_limit):
    query = sql.SQL("""
        WITH aged AS (
            SELECT trace_id, max(received_at) AS last_received_at, count(*) AS span_count,
                   bool_or(attributes ? 'aegis.action.id' OR
                           starts_with(coalesce(attributes->>'aegis.mapping.version', ''), 'aegis.governance.'))
                   AS has_action
            FROM {spans} GROUP BY trace_id HAVING max(received_at) < %s
        ), classified AS MATERIALIZED (
            SELECT *, has_action OR EXISTS (
                SELECT 1 FROM {approvals} a WHERE a.trace_id = aged.trace_id::text
            ) AS protected
            FROM aged
        ), batch AS (
            SELECT trace_id, last_received_at, span_count,
                   sum(span_count) OVER (ORDER BY last_received_at, trace_id ROWS UNBOUNDED PRECEDING) AS cumulative
            FROM classified
            WHERE NOT protected AND span_count <= %s
            ORDER BY last_received_at, trace_id LIMIT %s
        )
        SELECT
            (SELECT count(*) FROM classified WHERE protected) AS protected_traces,
            (SELECT count(*) FROM classified WHERE NOT protected) AS eligible_traces,
            (SELECT count(*) FROM classified WHERE NOT protected AND span_count > %s) AS oversized_traces,
            coalesce(jsonb_agg(jsonb_build_array(trace_id::text, span_count, last_received_at)
                ORDER BY last_received_at, trace_id), '[]'::jsonb) AS candidates
        FROM batch WHERE cumulative <= %s
    """).format(spans=store.relation("spans"), approvals=store.relation("approvals"))
    return connection.execute(query, (cutoff, MAX_SPANS, trace_limit, MAX_SPANS, MAX_SPANS)).fetchone()


def _fingerprint(candidates) -> str:
    return hashlib.sha256(json.dumps(candidates, separators=(",", ":")).encode()).hexdigest()


def preview_retention(store: PostgresSpanStore, before: date, trace_limit: int) -> dict:
    if not 1 <= trace_limit <= MAX_TRACES:
        raise MaintenanceError("invalid_trace_limit")
    cutoff = datetime.combine(before, time.min, timezone.utc)
    with store.connection() as connection:
        require_live(store, connection)
        clock = connection.execute("SELECT clock_timestamp() AS now, current_database() AS database").fetchone()
        if cutoff > clock["now"]:
            raise MaintenanceError("future_cutoff")
        scope = _retention_scope(store, connection, cutoff, trace_limit)
        candidates = scope.pop("candidates")
        span_count = sum(candidate[1] for candidate in candidates)
        result = {
            **scope, "database": clock["database"], "schema": store.schema, "cutoff": cutoff,
            "trace_count": len(candidates), "span_count": span_count,
        }
        if not candidates:
            return {"status": "nothing_selected", **result}
        try:
            plan = connection.execute(sql.SQL("""
                INSERT INTO {} (id, cutoff, trace_limit, trace_count, span_count, fingerprint, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, statement_timestamp() + interval '15 minutes')
                RETURNING id, expires_at
            """).format(store.relation("retention_runs")), (
                uuid4(), cutoff, trace_limit, len(candidates), span_count, _fingerprint(candidates),
            )).fetchone()
        except InsufficientPrivilege:
            raise MaintenanceError("permission_denied") from None
        return {"status": "preview", **result, **plan}


def apply_retention(store: PostgresSpanStore, operation_id: UUID) -> dict:
    with store.connection() as connection:
        require_live(store, connection)
        plans = store.relation("retention_runs")
        spans = store.relation("spans")
        try:
            plan = connection.execute(sql.SQL("SELECT * FROM {} WHERE id = %s FOR UPDATE NOWAIT").format(plans),
                                      (operation_id,)).fetchone()
            if plan is None:
                raise MaintenanceError("preview_not_found")
            if plan["applied_at"] is None:
                # Prevent a late Span or approval binding from appearing between the check and DELETE.
                connection.execute(sql.SQL("LOCK TABLE {}, {} IN SHARE ROW EXCLUSIVE MODE NOWAIT").format(
                    store.relation("approvals"), spans))
                now = connection.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
                if plan["expires_at"] <= now:
                    raise MaintenanceError("preview_expired")
                current = _retention_scope(store, connection, plan["cutoff"], plan["trace_limit"])
                candidates = current["candidates"]
                if _fingerprint(candidates) != plan["fingerprint"]:
                    raise MaintenanceError("preview_changed")
                deleted = connection.execute(sql.SQL("DELETE FROM {} WHERE trace_id = ANY(%s::bpchar[])").format(spans),
                                             ([candidate[0] for candidate in candidates],)).rowcount
                if deleted != plan["span_count"]:
                    raise MaintenanceError("preview_changed")
                plan["applied_at"] = connection.execute(sql.SQL("""
                    UPDATE {} SET applied_at = clock_timestamp() WHERE id = %s RETURNING applied_at
                """).format(plans), (operation_id,)).fetchone()["applied_at"]
        except LockNotAvailable:
            raise MaintenanceError("database_busy") from None
        except InsufficientPrivilege:
            raise MaintenanceError("permission_denied") from None
        return {"status": "applied", **{key: plan[key] for key in (
            "id", "cutoff", "trace_count", "span_count", "applied_at",
        )}}

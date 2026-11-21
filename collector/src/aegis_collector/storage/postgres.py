"""Transactional, immutable-span storage with derived trace summaries."""

import re
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import asdict
from importlib.resources import files

import psycopg
from psycopg import IsolationLevel, sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..ingestion.otlp import SpanRecord
from .approvals import ApprovalStore
from .reviewed import ReviewedActionStore
from .workbench import ActionWorkbenchStore


MIGRATIONS = (
    "001_initial.sql",
    "002_llm_spans.sql",
    "003_approvals.sql",
    "004_reviewed_actions.sql",
    "005_action_reconciliations.sql",
    "006_maintenance.sql",
)
SCHEMA_VERSIONS = tuple(range(1, len(MIGRATIONS) + 1))


class StorageError(RuntimeError):
    pass


class PostgresSpanStore(ApprovalStore, ReviewedActionStore, ActionWorkbenchStore):
    def __init__(self, database_url: str, schema: str = "aegis"):
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", schema):
            raise ValueError("invalid database schema name")
        if not database_url:
            raise ValueError("database configuration is required")
        self.database_url = database_url
        self.schema = schema
        self.migration_lock = "aegis-migration:" + schema
        self._table = sql.SQL("{}.spans").format(sql.Identifier(schema))

    @contextmanager
    def connection(self, *, readonly: bool = False):
        try:
            with psycopg.connect(
                self.database_url, connect_timeout=3, options="-c statement_timeout=5000 -c timezone=UTC", row_factory=dict_row
            ) as connection:
                if readonly:
                    connection.isolation_level = IsolationLevel.REPEATABLE_READ
                    connection.read_only = True
                yield connection
        except psycopg.Error:
            raise StorageError("database operation failed") from None

    def relation(self, name: str) -> sql.Identifier:
        return sql.Identifier(self.schema, name)

    def versions(self, connection) -> tuple[int, ...]:
        exists = connection.execute("SELECT to_regclass(%s) IS NOT NULL AS present",
                                    (f"{self.schema}.schema_version",)).fetchone()
        if not exists["present"]:
            return ()
        query = sql.SQL("SELECT version FROM {} ORDER BY version").format(self.relation("schema_version"))
        return tuple(row["version"] for row in connection.execute(query))

    def apply_migrations(self, connection) -> None:
        connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.migration_lock,))
        present = self.versions(connection)
        if present != SCHEMA_VERSIONS[:len(present)]:
            raise StorageError("unsupported schema version")
        if present == SCHEMA_VERSIONS:
            return
        if 6 in present:
            state = connection.execute(sql.SQL("SELECT restored_at FROM {}").format(
                self.relation("maintenance_state"))).fetchone()
            if not state or state["restored_at"] is not None:
                raise StorageError("cannot migrate a recovery copy")
        version_table = self.relation("schema_version")
        migrations = files("aegis_collector.storage").joinpath("migrations")
        for version in SCHEMA_VERSIONS[len(present):]:
            script = migrations.joinpath(MIGRATIONS[version - 1]).read_text(encoding="utf-8")
            connection.execute(sql.SQL(script).format(schema=sql.Identifier(self.schema)))
            connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (%s)").format(version_table), (version,))

    def migrate(self) -> None:
        with self.connection() as connection:
            connection.execute("SET LOCAL lock_timeout = '5s'")
            connection.execute("SET LOCAL statement_timeout = '120s'")
            self.apply_migrations(connection)

    def ping(self) -> None:
        with self.connection(readonly=True) as connection:
            connection.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(self._table))
            connection.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(self._approvals))
            connection.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(self._reviewed))
            connection.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(self._reconciliations))
            if self.versions(connection) != SCHEMA_VERSIONS:
                raise StorageError("database schema migration is required")
            row = connection.execute(sql.SQL("SELECT 1 FROM {}").format(self.relation("maintenance_state"))).fetchone()
            if row is None:
                raise StorageError("database maintenance state is missing")

    def insert(self, records: Sequence[SpanRecord]) -> int:
        if not records:
            return 0
        columns = list(asdict(records[0]))
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT (trace_id, span_id) DO NOTHING").format(
            self._table,
            sql.SQL(", ").join(sql.Identifier(key) for key in columns),
            sql.SQL(", ").join(sql.Placeholder() for _ in columns),
        )
        values = []
        for record in records:
            data = asdict(record)
            values.append(tuple(Jsonb(data[key]) if key in ("resource", "scope", "attributes", "events") else data[key] for key in columns))
        with self.connection() as connection:
            with connection.cursor() as cursor:
                cursor.executemany(statement, values)
                return cursor.rowcount

    def _aggregate(self):
        return sql.SQL("""
            SELECT trace_id, MIN(start_time_ns) AS start_time_unix_nano,
                   MAX(end_time_ns) AS end_time_unix_nano,
                   MAX(end_time_ns) - MIN(start_time_ns) AS duration_ns,
                   COUNT(*) AS span_count,
                   CASE WHEN BOOL_OR(status = 'ERROR') THEN 'ERROR' ELSE 'UNSET' END AS status,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT agent_name ORDER BY agent_name), NULL) AS agent_names,
                   CASE
                     WHEN BOOL_OR(attributes->>'aegis.mapping.version' = 'aegis.graph.v1' AND attributes->>'aegis.graph.outcome' = 'error') THEN 'error'
                     WHEN BOOL_OR(attributes->>'aegis.mapping.version' = 'aegis.graph.v1' AND attributes->>'aegis.graph.outcome' = 'cancelled') THEN 'cancelled'
                     WHEN BOOL_OR(attributes->>'aegis.mapping.version' = 'aegis.graph.v1' AND attributes->>'aegis.graph.outcome' = 'closed') THEN 'closed'
                     WHEN BOOL_OR(attributes->>'aegis.mapping.version' = 'aegis.graph.v1' AND attributes->>'aegis.graph.outcome' = 'completed') THEN 'completed'
                     ELSE NULL END AS graph_outcome,
                   CASE
                     WHEN BOOL_OR(governed AND outcome = 'denied') THEN 'denied'
                     WHEN BOOL_OR(governed AND outcome IN ('error', 'cancelled')) THEN 'tool_error'
                     WHEN BOOL_OR(governed AND mapping = 'aegis.governance.v2'
                                  AND phase = 'request' AND outcome = 'awaiting_approval') THEN 'approval_requested'
                     WHEN BOOL_OR(governed AND mapping = 'aegis.governance.v2'
                                  AND phase = 'execute' AND outcome = 'completed') THEN 'review_tool_returned'
                     ELSE NULL END AS governance_signal
            FROM {} CROSS JOIN LATERAL (
                SELECT operation = 'execute_tool' AND kind = 'INTERNAL'
                       AND attributes->>'aegis.mapping.version' IN ('aegis.governance.v1', 'aegis.governance.v2') AS governed,
                       attributes->>'aegis.mapping.version' AS mapping,
                       attributes->>'aegis.approval.phase' AS phase,
                       attributes->>'aegis.action.outcome' AS outcome
            ) AS governance
            GROUP BY trace_id
        """).format(self._table)

    def list_traces(
        self, *, limit=50, offset=0, agent_name=None, service_name=None,
        status=None, started_after_ns=None, started_before_ns=None,
    ) -> dict:
        clauses = []
        params = []
        for column, value in (("agent_name", agent_name), ("service_name", service_name)):
            if value is not None:
                clauses.append(sql.SQL("EXISTS (SELECT 1 FROM {} s WHERE s.trace_id=t.trace_id AND s.{}=%s)").format(self._table, sql.Identifier(column)))
                params.append(value)
        for column, operator, value in (
            ("status", "=", status),
            ("start_time_unix_nano", ">=", started_after_ns),
            ("start_time_unix_nano", "<=", started_before_ns),
        ):
            if value is not None:
                clauses.append(sql.SQL("{} {} %s").format(sql.Identifier(column), sql.SQL(operator)))
                params.append(value)
        where = sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("TRUE")
        def select_query(selection):
            return sql.SQL("WITH traces AS ({}) SELECT {} FROM traces t WHERE {}").format(self._aggregate(), selection, where)
        with self.connection(readonly=True) as connection:
            total = connection.execute(select_query(sql.SQL("COUNT(*) AS total")), params).fetchone()["total"]
            query = select_query(sql.SQL("*")) + sql.SQL(" ORDER BY start_time_unix_nano DESC, trace_id ASC LIMIT %s OFFSET %s")
            items = connection.execute(query, [*params, limit, offset]).fetchall()
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def trace_detail(self, trace_id: str) -> dict | None:
        with self.connection(readonly=True) as connection:
            summary = connection.execute(
                sql.SQL("WITH traces AS ({}) SELECT * FROM traces WHERE trace_id=%s").format(self._aggregate()), [trace_id]
            ).fetchone()
            if summary is None:
                return None
            rows = connection.execute(
                sql.SQL("SELECT * FROM {} WHERE trace_id=%s ORDER BY start_time_ns, span_id").format(self._table), [trace_id]
            ).fetchall()
        spans = []
        for row in rows:
            row.pop("received_at")
            row["start_time_unix_nano"] = row.pop("start_time_ns")
            row["end_time_unix_nano"] = row.pop("end_time_ns")
            spans.append(row)
        identifiers = {span["span_id"] for span in spans}
        missing = sorted({span["parent_span_id"] for span in spans if span["parent_span_id"] and span["parent_span_id"] not in identifiers})
        return {"trace": summary, "spans": spans, "missing_parent_ids": missing}

    def list_security_events(self, *, limit=20, offset=0, **filters):
        attributes={'subject':'aegis.subject.id','tool':'gen_ai.tool.name','permission':'aegis.tool.permission',
            'action_id':'aegis.action.id','effect':'aegis.decision.effect','outcome':'aegis.action.outcome'}
        clauses=[sql.SQL("attributes->>'aegis.mapping.version' IN ('aegis.governance.v1','aegis.governance.v2') AND operation='execute_tool' AND kind='INTERNAL'")]
        params=[]
        for key,attribute in attributes.items():
            if filters.get(key) is not None:
                clauses.append(sql.SQL('attributes->>%s = %s'));params.extend((attribute,filters[key]))
        for column in ('service_name','trace_id'):
            if filters.get(column) is not None:
                clauses.append(sql.SQL('{} = %s').format(sql.Identifier(column)));params.append(filters[column])
        for key,operator in (('started_after_ns','>='),('started_before_ns','<=')):
            if filters.get(key) is not None:
                clauses.append(sql.SQL('start_time_ns {} %s').format(sql.SQL(operator)));params.append(filters[key])
        where=sql.SQL(' AND ').join(clauses)
        selection=sql.SQL("""trace_id,span_id,service_name,agent_name,status,
            start_time_ns AS start_time_unix_nano,end_time_ns AS end_time_unix_nano,
            attributes->>'aegis.action.id' AS action_id,attributes->>'gen_ai.tool.name' AS tool,
            attributes->>'aegis.subject.id' AS subject,attributes->>'aegis.tool.permission' AS permission,
            attributes->>'aegis.policy.revision' AS policy_revision,attributes->>'aegis.decision.rule_id' AS rule_id,
            attributes->>'aegis.decision.effect' AS effect,attributes->>'aegis.decision.reason' AS reason,
            attributes->>'aegis.action.outcome' AS outcome""")
        with self.connection(readonly=True) as connection:
            total=connection.execute(sql.SQL('SELECT COUNT(*) AS total FROM {} WHERE {}').format(self._table,where),params).fetchone()['total']
            items=connection.execute(sql.SQL('SELECT {} FROM {} WHERE {} ORDER BY start_time_ns DESC,trace_id ASC,span_id ASC LIMIT %s OFFSET %s').format(selection,self._table,where),[*params,limit,offset]).fetchall()
        return dict(items=items,total=total,limit=limit,offset=offset)

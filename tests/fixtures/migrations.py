"""Simulate pre-maintenance schemas within integration test transactions."""

from psycopg import sql


def remove_maintenance(connection, schema):
    for name in ("retention_runs", "maintenance_state"):
        connection.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(schema, name)))
    for name in ("spans_received_idx", "approvals_trace_idx"):
        connection.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(schema, name)))
    connection.execute(sql.SQL("DELETE FROM {} WHERE version = 6").format(sql.Identifier(schema, "schema_version")))

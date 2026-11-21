CREATE TABLE {schema}.maintenance_state (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    workspace_id uuid NOT NULL DEFAULT gen_random_uuid(),
    restored_at timestamptz
);
INSERT INTO {schema}.maintenance_state DEFAULT VALUES;

CREATE TABLE {schema}.retention_runs (
    id uuid PRIMARY KEY,
    cutoff timestamptz NOT NULL,
    trace_limit integer NOT NULL CHECK (trace_limit BETWEEN 1 AND 500),
    trace_count integer NOT NULL CHECK (trace_count BETWEEN 1 AND trace_limit),
    span_count integer NOT NULL CHECK (span_count BETWEEN trace_count AND 10000),
    fingerprint text NOT NULL CHECK (length(fingerprint) = 64),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    expires_at timestamptz NOT NULL,
    applied_at timestamptz,
    CHECK (expires_at > created_at),
    CHECK (applied_at IS NULL OR applied_at >= created_at)
);
CREATE INDEX retention_runs_applied_idx ON {schema}.retention_runs (applied_at DESC) WHERE applied_at IS NOT NULL;
CREATE INDEX spans_received_idx ON {schema}.spans (received_at);
CREATE INDEX approvals_trace_idx ON {schema}.approvals (trace_id) WHERE trace_id IS NOT NULL;

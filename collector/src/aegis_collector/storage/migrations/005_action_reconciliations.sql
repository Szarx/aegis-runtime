CREATE TABLE {schema}.action_reconciliations (
    action_id text NOT NULL REFERENCES {schema}.reviewed_actions(action_id),
    revision integer NOT NULL CHECK (revision BETWEEN 1 AND 100),
    request_id text NOT NULL,
    conclusion text NOT NULL CHECK (conclusion IN ('verified_completed','verified_failed','inconclusive')),
    evidence text NOT NULL,
    reviewer text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (action_id, revision),
    UNIQUE (action_id, request_id)
);

CREATE INDEX spans_action_evidence_idx ON {schema}.spans ((attributes->>'aegis.action.id'), start_time_ns, trace_id, span_id);

-- Mission 214: INDEPENDENT reference receiver ledger for disposable testing.
-- No BrAPI/GenX normative schema or production deployment implied.
-- Kept physically separate from the illustrative sender outbox tables:
-- the receiver must recognize stable delivery identity without sender queries.
-- Retention is deliberately unbounded in this reference; production policy
-- must bound replay horizons without allowing premature duplicate effects.

CREATE TABLE IF NOT EXISTS genx_reference_receiver_inbox (
    source_id      TEXT NOT NULL CHECK (char_length(source_id) BETWEEN 1 AND 128),
    event_id       UUID NOT NULL,
    payload        JSONB NOT NULL,
    received_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (source_id, event_id)
);

CREATE TABLE IF NOT EXISTS genx_reference_receiver_effects (
    source_id      TEXT NOT NULL,
    event_id       UUID NOT NULL,
    applied_payload JSONB NOT NULL,
    applied_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (source_id, event_id),
    FOREIGN KEY (source_id, event_id)
        REFERENCES genx_reference_receiver_inbox(source_id, event_id)
        ON DELETE RESTRICT
);

-- Mission 216: illustrative sender-only bounded retry and quarantine.
-- Apply ONLY to the disposable, isolated reference database. This migration
-- does not establish a GenX contract, policy or production schema.
ALTER TABLE genx_reference_outbox
    ADD COLUMN IF NOT EXISTS retry_after TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS last_failure_code TEXT,
    ADD COLUMN IF NOT EXISTS quarantined_at TIMESTAMPTZ;

-- Expand only the previously published *reference* table's state check.
ALTER TABLE genx_reference_outbox
    DROP CONSTRAINT IF EXISTS genx_reference_outbox_state_check;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'genx_reference_outbox'::regclass
        AND conname = 'genx_reference_outbox_recovery_state_check'
    ) THEN
        ALTER TABLE genx_reference_outbox ADD CONSTRAINT
        genx_reference_outbox_recovery_state_check
        CHECK (state IN ('pending', 'leased', 'delivered',
                        'retry_wait', 'dead_letter'));
    END IF;
END $$;

ALTER TABLE genx_reference_outbox
    DROP CONSTRAINT IF EXISTS genx_reference_outbox_failure_code_check;
ALTER TABLE genx_reference_outbox ADD CONSTRAINT
    genx_reference_outbox_failure_code_check
    CHECK (last_failure_code IS NULL OR last_failure_code IN (
        'receiver_unavailable', 'ambiguous_delivery', 'permanent_rejection',
        'inconsistent_receipt', 'attempts_exhausted'
    ));

CREATE INDEX IF NOT EXISTS idx_genx_reference_outbox_recovery
    ON genx_reference_outbox (state, retry_after, lease_expires_at)
    WHERE state IN ('retry_wait', 'leased', 'pending');

-- Separate append-only synthetic operator-review audit. There is NO
-- cascading removal of receiver or business facts by a quarantine action.
CREATE TABLE IF NOT EXISTS genx_reference_recovery_reviews (
    review_id       UUID PRIMARY KEY,
    event_id        UUID NOT NULL REFERENCES genx_reference_outbox(event_id),
    operator_id     UUID NOT NULL,
    receipt_state   TEXT NOT NULL
        CHECK (receipt_state IN ('applied','missing','unknown','inconsistent')),
    decision        TEXT NOT NULL CHECK (decision IN ('requeued','held')),
    reason_code     TEXT NOT NULL CHECK (reason_code IN (
        'operator_review', 'receiver_unavailable', 'inconsistent_receipt')),
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS idx_genx_reference_recovery_reviews_event
    ON genx_reference_recovery_reviews (event_id, reviewed_at);

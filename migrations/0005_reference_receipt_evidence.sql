-- Mission 217: disposable, non-normative evidence for manual recovery review.
-- The evidence is a sender-side record of a reference receiver claim.
-- It is NOT a signature, attestation, authorization decision, or trusted
-- third-party receipt. The original business/outbox rows are unchanged.
CREATE TABLE IF NOT EXISTS genx_reference_receipt_evidence (
    review_id           UUID PRIMARY KEY
                        REFERENCES genx_reference_recovery_reviews(review_id),
    source_id           TEXT NOT NULL
                        CHECK (char_length(source_id) BETWEEN 1 AND 128),
    expected_digest     TEXT NOT NULL
                        CHECK (expected_digest ~ '^[0-9a-f]{64}$'),
    observed_digest     TEXT
                        CHECK (observed_digest IS NULL OR
                               observed_digest ~ '^[0-9a-f]{64}$'),
    verification        TEXT NOT NULL CHECK (verification IN (
                            'matched','missing','conflict',
                            'inconsistent','unverifiable')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
-- No raw payload, connection string, token, message body or exception text.

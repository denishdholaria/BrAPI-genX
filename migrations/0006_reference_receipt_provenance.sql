-- Mission 218: ONLY a synthetic sender-side, opt-in reference provenance lab.
-- NOT a ratified tenant/source authority, secure receiver identity, or D-22.
-- The binding must be recorded before an event enters dead-letter quarantine.
CREATE TABLE IF NOT EXISTS genx_reference_event_sources (
    event_id UUID PRIMARY KEY REFERENCES genx_reference_outbox(event_id)
        ON DELETE CASCADE,
    source_id TEXT NOT NULL CHECK (
        char_length(source_id) BETWEEN 1 AND 128),
    receiver_id TEXT NOT NULL CHECK (
        char_length(receiver_id) BETWEEN 1 AND 128),
    bound_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
-- No raw receipt, MAC, callback exception, sender/receiver shared secret,
-- connection string, arbitrary operator text or payload is retained.
CREATE TABLE IF NOT EXISTS genx_reference_provenance_reviews (
    review_id UUID PRIMARY KEY REFERENCES genx_reference_recovery_reviews(review_id)
        ON DELETE CASCADE,
    receiver_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'verified', 'unverifiable', 'scope_conflict',
        'challenge_mismatch', 'expired', 'future', 'replayed')),
    receipt_id UUID UNIQUE,
    issued_at BIGINT,
    challenge_digest TEXT NOT NULL CHECK (
        challenge_digest ~ '^[0-9a-f]{64}$'),
    CHECK ((status = 'verified') = (receipt_id IS NOT NULL)),
    CHECK ((receipt_id IS NULL) = (issued_at IS NULL))
);

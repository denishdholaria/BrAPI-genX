-- Mission 213: EXPERIMENTAL reference outbox + illustrative business effect.
-- Not a published GenX wire contract or production migration prescription.
-- Apply only in a disposable, explicitly isolated test database.
-- Records deliberately do NOT reference idempotency rows with a foreign key:
-- the idempotency tombstone is separately expirable; a committed business
-- mutation and its outbox audit must not be cascade-deleted on its expiry.
CREATE TABLE IF NOT EXISTS genx_reference_business_effects (
    effect_id        UUID PRIMARY KEY,
    tenant_id        UUID NOT NULL,
    client_id        UUID NOT NULL,
    principal_id     UUID NOT NULL,
    operation_id     TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL,
    fingerprint      TEXT NOT NULL,
    business_value   JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (tenant_id, client_id, principal_id, operation_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS genx_reference_outbox (
    event_id         UUID PRIMARY KEY,
    effect_id        UUID NOT NULL UNIQUE
                     REFERENCES genx_reference_business_effects(effect_id),
    payload          JSONB NOT NULL,
    state            TEXT NOT NULL DEFAULT 'pending'
                     CHECK (state IN ('pending', 'leased', 'delivered')),
    attempts         INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    lease_owner      TEXT,
    lease_token      UUID,
    lease_expires_at TIMESTAMPTZ,
    delivered_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS idx_genx_reference_outbox_dispatch
    ON genx_reference_outbox (state, lease_expires_at, created_at)
    WHERE state IN ('pending', 'leased');

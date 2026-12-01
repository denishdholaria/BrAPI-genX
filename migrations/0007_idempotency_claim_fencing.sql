-- Mission 223: durable fencing for every idempotency claim epoch.
-- Apply after 0001_idempotency_state.sql. Old clients fail closed: active
-- inserts require a token and completion/failure must consume the token.

ALTER TABLE genx_idempotency_records
    ADD COLUMN IF NOT EXISTS lease_token UUID;

-- Preserve already-running claims during an additive upgrade. Their old
-- workers will not know the token and therefore cannot complete/fail after
-- this migration; deploy by draining legacy workers before migration.
UPDATE genx_idempotency_records
SET lease_token = gen_random_uuid()
WHERE status IN ('claimed', 'in_progress', 'indeterminate')
  AND lease_token IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'genx_idempotency_records'::regclass
          AND conname = 'genx_idempotency_lease_token_state_check'
    ) THEN
        ALTER TABLE genx_idempotency_records
            ADD CONSTRAINT genx_idempotency_lease_token_state_check
            CHECK (
                (status IN ('claimed', 'in_progress', 'indeterminate')
                    AND lease_token IS NOT NULL)
                OR
                (status NOT IN ('claimed', 'in_progress', 'indeterminate')
                    AND lease_token IS NULL)
            ) NOT VALID;
    END IF;
END $$;

ALTER TABLE genx_idempotency_records
    VALIDATE CONSTRAINT genx_idempotency_lease_token_state_check;

CREATE OR REPLACE FUNCTION genx_idempotency_lease_fence_guard()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.status IN ('claimed', 'in_progress', 'indeterminate') THEN
        IF NEW.lease_token IS NULL THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'active idempotency claim requires a lease token';
        END IF;
    ELSIF NEW.lease_token IS NOT NULL THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'inactive idempotency state cannot retain a lease token';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.status IN ('completed', 'retryable_failure', 'terminal_failure')
           AND OLD.status <> 'in_progress' THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'worker completion or failure requires an in-progress claim';
        END IF;

        IF OLD.status = 'in_progress'
           AND NEW.status IN ('completed', 'retryable_failure', 'terminal_failure')
           AND (OLD.lease_token IS NULL OR NEW.lease_token IS NOT NULL) THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'worker completion or failure must consume its lease token';
        END IF;

        -- A different owner cannot take over an in-progress row without
        -- rotating the opaque token. Same-owner test fixtures may adjust only
        -- lease expiry; a real successful reacquisition always rotates it.
        IF OLD.status = 'in_progress'
           AND NEW.status = 'in_progress'
           AND NEW.lease_owner IS DISTINCT FROM OLD.lease_owner
           AND NEW.lease_token IS NOT DISTINCT FROM OLD.lease_token THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'claim takeover must rotate the lease token';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS genx_idempotency_lease_fence_guard
    ON genx_idempotency_records;

CREATE TRIGGER genx_idempotency_lease_fence_guard
BEFORE INSERT OR UPDATE ON genx_idempotency_records
FOR EACH ROW
EXECUTE FUNCTION genx_idempotency_lease_fence_guard();

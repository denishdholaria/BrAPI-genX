"""PostgreSQL-backed idempotency state machine tests."""

import os
import sys
import uuid
import threading
from datetime import timedelta, timezone, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brapi_genx.idempotency import (
    PostgresIdempotencyStore,
    IdempotencyIdentity,
    IdempotencyStatus,
    LeaseOwnershipLostError,
)

DSN = os.environ.get("GENX_IDEMPOTENCY_DSN", "postgresql://postgres:postgres@localhost/brapi_genx_idempotency")


@pytest.fixture(scope="module")
def store():
    s = PostgresIdempotencyStore(DSN, response_ttl=timedelta(days=7), tombstone_ttl=timedelta(days=30), lease_seconds=2)
    s.migrate()
    s.purge()
    yield s
    s.purge()


def make_identity():
    return IdempotencyIdentity(
        tenant_id=uuid.uuid4(),
        client_id=uuid.uuid4(),
        principal_id=uuid.uuid4(),
        operation_id="genxSubmitAsyncJob",
        idempotency_key=f"key-{uuid.uuid4()}",
    )


def test_new_claim_and_complete(store):
    ident = make_identity()
    rec, disp = store.claim(ident, "fp1")
    assert disp == "acquired"
    assert rec.status == IdempotencyStatus.IN_PROGRESS
    assert rec.lease_token is not None
    store.complete(ident, "fp1", rec.lease_token, 202,
                   {"jobDbId": "JOB_0001"}, "application/json")
    rec2 = store.get(ident)
    assert rec2.status == IdempotencyStatus.COMPLETED
    assert rec2.response_http_status == 202
    assert rec2.response_body == {"jobDbId": "JOB_0001"}
    assert rec2.canonicalization_profile == "jcs-rfc8785:v1"


def test_replay_same_fingerprint(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "fp1")
    assert disp == "acquired" and claimed.lease_token is not None
    store.complete(ident, "fp1", claimed.lease_token, 200, {"ok": True})
    rec, disp = store.claim(ident, "fp1")
    assert disp == "replay"
    assert rec.status == IdempotencyStatus.COMPLETED


def test_conflict_different_fingerprint(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "fp1")
    assert disp == "acquired" and claimed.lease_token is not None
    store.complete(ident, "fp1", claimed.lease_token, 200, {"ok": True})
    rec, disp = store.claim(ident, "fp2")
    assert disp == "conflict"


def test_concurrent_reservation_only_one_acquired(store):
    ident = make_identity()
    results = []
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        r, d = store.claim(ident, "fp1")
        results.append(d)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start()
    t1.join(); t2.join()
    assert sorted(results) == ["acquired", "in_progress"]


def test_concurrent_conflicting_fingerprints(store):
    ident = make_identity()
    results = []
    barrier = threading.Barrier(2)

    def worker(fp):
        barrier.wait()
        r, d = store.claim(ident, fp)
        results.append((fp, d))

    t1 = threading.Thread(target=worker, args=("fpA",))
    t2 = threading.Thread(target=worker, args=("fpB",))
    t1.start(); t2.start()
    t1.join(); t2.join()
    # one acquired, the other conflict (or in_progress after fp mismatch? conflict expected)
    disps = [d for _, d in results]
    assert "conflict" in disps or "in_progress" in disps
    # at least one acquired
    assert "acquired" in disps


def test_lease_expiry_recovery(store):
    ident = make_identity()
    rec, disp = store.claim(ident, "fp1", lease_owner="procA")
    assert disp == "acquired"
    # wait for lease to expire
    import time
    time.sleep(2.5)
    rec2, disp2 = store.claim(ident, "fp1", lease_owner="procB")
    assert disp2 == "acquired"
    assert rec2.lease_owner == "procB"
    assert rec2.lease_token is not None and rec2.lease_token != rec.lease_token


def test_stale_complete_and_fail_are_fenced_after_same_owner_reclaim(store):
    ident = make_identity()
    owner = "reused-worker-name"
    first, disposition = store.claim(ident, "fence-fingerprint", lease_owner=owner)
    assert disposition == "acquired" and first.lease_token is not None
    import psycopg
    with psycopg.connect(DSN) as conn:
        with conn.transaction():
            conn.execute(
                "UPDATE genx_idempotency_records SET lease_expires_at="
                "clock_timestamp()-interval '1 second' WHERE tenant_id=%s "
                "AND client_id=%s AND principal_id=%s AND operation_id=%s "
                "AND idempotency_key=%s", ident.as_tuple())
    second, disposition = store.claim(ident, "fence-fingerprint", lease_owner=owner)
    assert disposition == "acquired"
    assert second.lease_token is not None and second.lease_token != first.lease_token

    before = store.get(ident)
    with pytest.raises(LeaseOwnershipLostError):
        store.complete(ident, "fence-fingerprint", first.lease_token, 202,
                       {"stale": "completion"})
    with pytest.raises(LeaseOwnershipLostError):
        store.fail(ident, "fence-fingerprint", first.lease_token,
                   retryable=True, failure_kind="stale_worker")
    with pytest.raises(LeaseOwnershipLostError):
        store.complete(ident, "fence-fingerprint", uuid.uuid4(), 202,
                       {"forged": "token"})

    after = store.get(ident)
    assert before.status == after.status == IdempotencyStatus.IN_PROGRESS
    assert after.lease_owner == owner
    assert after.lease_token == second.lease_token
    assert after.response_body is None and after.failure_kind is None

    completed = store.complete(ident, "fence-fingerprint", second.lease_token,
                               202, {"accepted": "B"})
    assert completed.status == IdempotencyStatus.COMPLETED
    assert completed.lease_token is None
    with pytest.raises(LeaseOwnershipLostError):
        store.fail(ident, "fence-fingerprint", second.lease_token,
                   retryable=True, failure_kind="after_completion")
    with pytest.raises(LeaseOwnershipLostError):
        store.complete(ident, "fence-fingerprint", second.lease_token,
                       202, {"duplicate": True})
    final = store.get(ident)
    assert final.status == IdempotencyStatus.COMPLETED
    assert final.response_body == {"accepted": "B"}
    assert final.failure_kind is None


def test_expired_lease_is_rejected_before_takeover(store):
    ident = make_identity()
    first, disposition = store.claim(ident, "expiry-fingerprint", lease_owner="worker-A")
    assert disposition == "acquired" and first.lease_token is not None
    import time
    time.sleep(2.5)
    with pytest.raises(LeaseOwnershipLostError):
        store.complete(ident, "expiry-fingerprint", first.lease_token, 202,
                       {"late": True})
    unchanged = store.get(ident)
    assert unchanged.status == IdempotencyStatus.IN_PROGRESS
    assert unchanged.lease_token == first.lease_token
    assert unchanged.response_body is None
    second, disposition = store.claim(ident, "expiry-fingerprint", lease_owner="worker-B")
    assert disposition == "acquired"
    assert second.lease_token != first.lease_token
    store.complete(ident, "expiry-fingerprint", second.lease_token, 202,
                   {"accepted": "B"})


def test_wrong_fingerprint_does_not_consume_current_token(store):
    ident = make_identity()
    claimed, disposition = store.claim(ident, "correct-fingerprint")
    assert disposition == "acquired" and claimed.lease_token is not None
    with pytest.raises(LeaseOwnershipLostError):
        store.complete(ident, "wrong-fingerprint", claimed.lease_token, 202,
                       {"must": "not-write"})
    unchanged = store.get(ident)
    assert unchanged.status == IdempotencyStatus.IN_PROGRESS
    assert unchanged.lease_token == claimed.lease_token
    assert unchanged.response_body is None
    store.complete(ident, "correct-fingerprint", claimed.lease_token, 202,
                   {"recovered": True})


def test_legacy_unfenced_completion_fails_closed_after_migration(store):
    ident = make_identity()
    claimed, disposition = store.claim(ident, "legacy-fingerprint")
    assert disposition == "acquired" and claimed.lease_token is not None
    import psycopg
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation,
                           match="inactive idempotency state cannot retain a lease token"):
            conn.execute(
                "UPDATE genx_idempotency_records SET status='completed' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                ident.as_tuple(),
            )
        conn.rollback()
    unchanged = store.get(ident)
    assert unchanged.status == IdempotencyStatus.IN_PROGRESS
    assert unchanged.lease_token == claimed.lease_token
    store.complete(ident, "legacy-fingerprint", claimed.lease_token, 202,
                   {"new-client": True})


def test_tenant_isolation(store):
    ident_a = make_identity()
    ident_b = IdempotencyIdentity(
        tenant_id=uuid.uuid4(),  # different tenant
        client_id=ident_a.client_id,
        principal_id=ident_a.principal_id,
        operation_id=ident_a.operation_id,
        idempotency_key=ident_a.idempotency_key,
    )
    claimed_a, disp_a = store.claim(ident_a, "fp1")
    assert disp_a == "acquired" and claimed_a.lease_token is not None
    store.complete(ident_a, "fp1", claimed_a.lease_token, 200, {"secret": "A"})
    # different tenant same key -> new record, no replay of A's response
    rec, disp = store.claim(ident_b, "fp1")
    assert disp == "acquired"


def test_cleanup_expired(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "fp1")
    assert disp == "acquired" and claimed.lease_token is not None
    store.complete(ident, "fp1", claimed.lease_token, 200, {"ok": True})
    # force tombstone expiry by direct update
    import psycopg
    with psycopg.connect(DSN) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("UPDATE genx_idempotency_records SET tombstone_expires_at=now()-interval '1 day', response_expires_at=now()-interval '1 day' WHERE idempotency_key=%s", (ident.idempotency_key,))
    deleted = store.cleanup_expired()
    assert deleted >= 1
    assert store.get(ident) is None


def test_failure_semantics(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "fp1")
    assert disp == "acquired" and claimed.lease_token is not None
    r = store.fail(ident, "fp1", claimed.lease_token, retryable=True,
                   failure_kind="business", failure_info={"msg": "boom"})
    assert r.status == IdempotencyStatus.RETRYABLE_FAILURE
    # retryable -> reclaim allowed
    rec, disp = store.claim(ident, "fp1")
    assert disp == "acquired"


def test_fingerprint_profile_persisted(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "fp1", canonicalization_profile="jcs-rfc8785:v1")
    assert disp == "acquired" and claimed.lease_token is not None
    store.complete(ident, "fp1", claimed.lease_token, 200, {"ok": True})
    rec = store.get(ident)
    assert rec.canonicalization_profile == "jcs-rfc8785:v1"
    assert rec.fingerprint_algorithm == "sha256"


def test_expired_result_withheld_before_cleanup_and_tombstone_persisted(store):
    """Expired response cannot be obtained by get, replay, or conflict."""
    import psycopg

    ident = make_identity()
    claimed, disp = store.claim(ident, "m210-fp")
    assert disp == "acquired" and claimed.lease_token is not None
    original = {"sensitive": "expired", "nested": {"crop": "cotton"}}
    store.complete(ident, "m210-fp", claimed.lease_token, 202, original,
                   response_headers={"X-Private": "source"})
    assert store.get(ident).response_body == original
    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_idempotency_records SET "
                "response_expires_at=now()-interval '1 minute', "
                "tombstone_expires_at=now()+interval '1 hour' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                ident.as_tuple())
    expired = store.get(ident)
    assert expired.response_expired
    assert expired.status == IdempotencyStatus.COMPLETED
    assert expired.response_body is None
    assert expired.response_headers is None
    assert expired.response_content_type is None
    assert expired.response_http_status is None
    replay, action = store.claim(ident, "m210-fp")
    assert action == "replay"
    assert replay.response_body is None
    conflict, action = store.claim(ident, "m210-different")
    assert action == "conflict"
    assert conflict.response_body is None
    assert store.cleanup_expired() == 0
    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status, response_body, response_headers, "
                "response_http_status, response_content_type, request_fingerprint "
                "FROM genx_idempotency_records "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                ident.as_tuple())
            values = cur.fetchone()
    assert values == ("tombstoned", None, None, None, None, "m210-fp")
    tombstone, action = store.claim(ident, "m210-fp")
    assert action == "replay"
    assert tombstone.status == IdempotencyStatus.TOMBSTONED
    assert tombstone.response_body is None
    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_idempotency_records SET "
                "tombstone_expires_at=now()-interval '1 minute' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                ident.as_tuple())
    assert store.cleanup_expired() >= 1
    assert store.get(ident) is None


def test_unexpired_result_fields_unchanged(store):
    ident = make_identity()
    claimed, disp = store.claim(ident, "m210-active")
    assert disp == "acquired" and claimed.lease_token is not None
    original = {"source": "active", "nested": {"version": 1}}
    store.complete(ident, "m210-active", claimed.lease_token, 200, original,
                   response_headers={"X-Source": "retained"})
    active = store.get(ident)
    assert not active.response_expired
    assert active.response_body == original
    assert active.response_http_status == 200
    assert active.response_headers == {"X-Source": "retained"}

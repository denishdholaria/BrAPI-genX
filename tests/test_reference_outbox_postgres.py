"""Mission 213: atomic mutation/outbox fault recovery on disposable PostgreSQL.

Synthetic business facts and sender only. This does not exercise external APIs,
transport, authorization, or universal exactly-once delivery.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brapi_genx.idempotency import IdempotencyIdentity, PostgresIdempotencyStore
from brapi_genx.reference_outbox import (
    CoordinationRejected, InjectedRollback, ReferenceOutboxCoordinator,
)


@pytest.fixture
def context():
    if (os.environ.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
            or not os.environ.get("GENX_IDEMPOTENCY_DSN")):
        pytest.skip("Mission 213 requires explicitly isolated PostgreSQL")
    import psycopg

    store = PostgresIdempotencyStore(
        os.environ["GENX_IDEMPOTENCY_DSN"],
        response_ttl=timedelta(days=7),
        tombstone_ttl=timedelta(days=30),
        lease_seconds=30,
    )
    store.migrate()
    coordinator = ReferenceOutboxCoordinator(store)
    coordinator.create_reference_tables()
    identities = []
    yield store, coordinator, identities
    # Scoped cleanup only: no TRUNCATE, database purge or shared test data deletion.
    with psycopg.connect(store.dsn) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                for ident in identities:
                    cur.execute(
                        "DELETE FROM genx_reference_outbox WHERE effect_id IN "
                        "(SELECT effect_id FROM genx_reference_business_effects "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s)",
                        ident.as_tuple(),
                    )
                    cur.execute(
                        "DELETE FROM genx_reference_business_effects "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s",
                        ident.as_tuple(),
                    )
                    cur.execute(
                        "DELETE FROM genx_idempotency_records "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s",
                        ident.as_tuple(),
                    )


def test_reference_adapter_refuses_nonisolated_database(context, monkeypatch):
    store, _, _ = context
    monkeypatch.delenv("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED")
    with pytest.raises(ValueError, match="isolated test database"):
        ReferenceOutboxCoordinator(store)
    monkeypatch.setenv("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED", "1")
    monkeypatch.setenv("GENX_IDEMPOTENCY_DSN", "postgresql://not-this-database")
    with pytest.raises(ValueError, match="isolated test database"):
        ReferenceOutboxCoordinator(store)


def new_claim(context, *, tenant=None, client=None, principal=None, key=None):
    store, _, identities = context
    ident = IdempotencyIdentity(
        tenant_id=tenant or uuid4(),
        client_id=client or uuid4(),
        principal_id=principal or uuid4(),
        operation_id="genxSubmitAsyncJob",
        idempotency_key=key or "m213-" + str(uuid4()),
    )
    identities.append(ident)
    owner = "m213-worker-" + str(uuid4())
    record, disposition = store.claim(ident, "m213-fingerprint", lease_owner=owner)
    assert disposition == "acquired"
    assert record.lease_token is not None
    return ident, owner, record.lease_token


def counts(store, identity):
    import psycopg
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT effect_id FROM genx_reference_business_effects "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                identity.as_tuple(),
            )
            rows = cur.fetchall()
            if not rows:
                return 0, 0
            cur.execute("SELECT count(*) FROM genx_reference_outbox WHERE effect_id=%s",
                        (rows[0][0],))
            return len(rows), cur.fetchone()[0]


def commit(context, identity, owner, lease_token, fault=None):
    return context[1].commit_claimed_effect(
        identity, "m213-fingerprint", owner, lease_token,
        {"source": "test business mutation"},
        {"event": "synthetic notification", "idempotencyKey": identity.idempotency_key},
        fault=fault,
    )


@pytest.mark.parametrize("fault", ["after_business", "after_outbox"])
def test_atomic_fault_rollback_and_retry(context, fault):
    store, _, _ = context
    identity, owner, lease_token = new_claim(context)
    with pytest.raises(InjectedRollback):
        commit(context, identity, owner, lease_token, fault=fault)
    assert counts(store, identity) == (0, 0)
    retained = store.get(identity)
    assert retained.status.value == "in_progress"
    assert retained.response_body is None
    effect = commit(context, identity, owner, lease_token)
    assert counts(store, identity) == (1, 1)
    replay, disposition = store.claim(identity, "m213-fingerprint")
    assert disposition == "replay"
    assert replay.response_body == {
        "effectId": str(effect.effect_id), "eventId": str(effect.event_id)
    }
    with pytest.raises(CoordinationRejected):
        commit(context, identity, owner, lease_token)
    assert counts(store, identity) == (1, 1)


def test_rejected_stale_worker_cannot_publish_after_reclaim(context):
    import psycopg
    store, _, _ = context
    identity, old_owner, old_token = new_claim(context)
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_idempotency_records SET lease_expires_at="
                "clock_timestamp()-interval '1 second' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                identity.as_tuple(),
            )
    new_owner = "m213-new-owner"
    replacement, disposition = store.claim(identity, "m213-fingerprint", lease_owner=new_owner)
    assert disposition == "acquired"
    assert replacement.lease_token is not None and replacement.lease_token != old_token
    with pytest.raises(CoordinationRejected):
        commit(context, identity, old_owner, old_token)
    assert counts(store, identity) == (0, 0)
    commit(context, identity, new_owner, replacement.lease_token)
    assert counts(store, identity) == (1, 1)


def test_same_owner_string_reuse_cannot_commit_with_stale_token(context):
    import psycopg
    store, _, _ = context
    identity, owner, old_token = new_claim(context)
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_idempotency_records SET lease_expires_at="
                "clock_timestamp()-interval '1 second' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                identity.as_tuple(),
            )
    replacement, disposition = store.claim(
        identity, "m213-fingerprint", lease_owner=owner)
    assert disposition == "acquired"
    assert replacement.lease_token is not None
    assert replacement.lease_token != old_token
    with pytest.raises(CoordinationRejected):
        commit(context, identity, owner, old_token)
    assert counts(store, identity) == (0, 0)
    commit(context, identity, owner, replacement.lease_token)
    assert counts(store, identity) == (1, 1)


def test_competing_same_owner_completions_are_serialized(context):
    store, _, _ = context
    identity, owner, lease_token = new_claim(context)
    def worker(_):
        try:
            return commit(context, identity, owner, lease_token)
        except CoordinationRejected:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(worker, range(2)))
    assert sum(v is not None for v in attempts) == 1
    assert counts(store, identity) == (1, 1)


def test_fingerprint_mismatch_blocks_business_and_outbox(context):
    store, coordinator, _ = context
    identity, owner, lease_token = new_claim(context)
    with pytest.raises(CoordinationRejected):
        coordinator.commit_claimed_effect(
            identity, "other-fingerprint", owner, lease_token,
            {"value": 1}, {"outbound": 1})
    assert counts(store, identity) == (0, 0)


def test_outbox_lease_fencing_release_and_ack(context):
    store, coordinator, _ = context
    identity, owner, lease_token = new_claim(context)
    committed = commit(context, identity, owner, lease_token)
    leased = coordinator.lease_next("worker-A")
    assert leased is not None and leased.event_id == committed.event_id
    assert leased.attempts == 1
    assert coordinator.lease_next("worker-B") is None
    assert not coordinator.acknowledge(leased.event_id, uuid4())
    assert coordinator.release(leased.event_id, leased.lease_token)
    second = coordinator.lease_next("worker-B")
    assert second.event_id == leased.event_id
    assert second.lease_token != leased.lease_token
    assert second.attempts == 2
    assert not coordinator.acknowledge(leased.event_id, leased.lease_token)
    assert coordinator.acknowledge(second.event_id, second.lease_token)
    assert coordinator.lease_next("worker-C") is None


def test_crash_after_external_send_before_ack_needs_downstream_dedup(context):
    import psycopg
    store, coordinator, _ = context
    identity, owner, lease_token = new_claim(context)
    committed = commit(context, identity, owner, lease_token)
    first = coordinator.lease_next("sender-before-crash", lease_seconds=60)
    assert first.event_id == committed.event_id
    # Simulated external send succeeded. The process crashed before ack.
    attempts = [first.event_id]
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_reference_outbox SET lease_expires_at="
                "clock_timestamp()-interval '1 second' WHERE event_id=%s",
                (first.event_id,),
            )
    second = coordinator.lease_next("sender-after-restart")
    assert second.event_id == first.event_id
    assert second.lease_token != first.lease_token
    assert second.attempts == 2
    attempts.append(second.event_id)
    assert not coordinator.acknowledge(first.event_id, first.lease_token)
    assert coordinator.acknowledge(second.event_id, second.lease_token)
    assert len(attempts) == 2  # Undeduplicated recipient sees *two* sends.
    assert len(set(attempts)) == 1  # Event key can support downstream dedup.


def test_business_and_outbox_survive_idempotency_tombstone_deletion(context):
    import psycopg
    store, _, _ = context
    identity, owner, lease_token = new_claim(context)
    commit(context, identity, owner, lease_token)
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_idempotency_records SET response_expires_at="
                "clock_timestamp()-interval '2 minute', tombstone_expires_at="
                "clock_timestamp()-interval '1 minute' "
                "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                "AND operation_id=%s AND idempotency_key=%s",
                identity.as_tuple(),
            )
    store.cleanup_expired()
    assert store.get(identity) is None
    assert counts(store, identity) == (1, 1)


def test_scope_isolation_same_key_different_tenant(context):
    store, _, _ = context
    shared = "m213-shared-" + str(uuid4())
    common_client, common_principal = uuid4(), uuid4()
    a, oa, ta = new_claim(
        context, tenant=uuid4(), client=common_client,
        principal=common_principal, key=shared,
    )
    b, ob, tb = new_claim(
        context, tenant=uuid4(), client=common_client,
        principal=common_principal, key=shared,
    )
    assert a.tenant_id != b.tenant_id
    assert a.client_id == b.client_id and a.principal_id == b.principal_id
    committed_a = commit(context, a, oa, ta)
    committed_b = commit(context, b, ob, tb)
    assert committed_a.effect_id != committed_b.effect_id
    assert counts(store, a) == (1, 1)
    assert counts(store, b) == (1, 1)

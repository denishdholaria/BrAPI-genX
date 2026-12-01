"""Mission 214: independent interpreter receiver against disposable PostgreSQL.

The receiver process does not import the sender code or share in-memory state.
This proves repeat-attempt deduplication against a *reference* receiver,
not a real network API, independently administered database or provider.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brapi_genx.idempotency import IdempotencyIdentity, PostgresIdempotencyStore
from brapi_genx.reference_outbox import ReferenceOutboxCoordinator

RECEIVER = ROOT / "Scripts/reference_receiver.py"
SCHEMA = ROOT / "migrations/0003_reference_receiver_inbox.sql"
FP = "m214-reference-fingerprint"


@pytest.fixture
def environment():
    if (os.environ.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
            or os.environ.get("GENX_RECEIVER_TEST_DATABASE_ISOLATED") != "1"
            or not os.environ.get("GENX_IDEMPOTENCY_DSN")
            or not os.environ.get("GENX_RECEIVER_DSN")):
        pytest.skip("Mission 215 requires two explicitly isolated PostgreSQL services")
    import psycopg

    dsn = os.environ["GENX_IDEMPOTENCY_DSN"]
    store = PostgresIdempotencyStore(
        dsn, response_ttl=timedelta(days=7),
        tombstone_ttl=timedelta(days=30), lease_seconds=30)
    store.migrate()
    outbox = ReferenceOutboxCoordinator(store)
    outbox.create_reference_tables()
    receiver_dsn = os.environ["GENX_RECEIVER_DSN"]
    from urllib.parse import urlsplit
    assert (urlsplit(dsn).hostname, urlsplit(dsn).port) != (
        urlsplit(receiver_dsn).hostname, urlsplit(receiver_dsn).port)
    with psycopg.connect(receiver_dsn) as conn:
        conn.execute(SCHEMA.read_text(encoding="utf-8"))
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.genx_idempotency_records')")
            assert cur.fetchone()[0] is None
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.genx_reference_receiver_inbox')")
            assert cur.fetchone()[0] is None
    source_ids, identities = [], []
    yield (store, outbox, source_ids, identities)
    # Delete strictly generated receiver and sender identities in dependency order.
    # Do not use TRUNCATE or any database-wide purge.
    with psycopg.connect(receiver_dsn) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                for source_id in source_ids:
                    cur.execute(
                        "DELETE FROM genx_reference_receiver_effects "
                        "WHERE source_id=%s", (source_id,))
                    cur.execute(
                        "DELETE FROM genx_reference_receiver_inbox "
                        "WHERE source_id=%s", (source_id,))
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                for ident in identities:
                    cur.execute(
                        "DELETE FROM genx_reference_outbox WHERE effect_id IN ("
                        " SELECT effect_id FROM genx_reference_business_effects "
                        " WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        " AND operation_id=%s AND idempotency_key=%s)",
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


def source(env):
    source_id = "m214-" + uuid4().hex
    env[2].append(source_id)
    return source_id


def received(env, source_id, event_id):
    import psycopg
    with psycopg.connect(os.environ["GENX_RECEIVER_DSN"]) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM genx_reference_receiver_inbox "
                "WHERE source_id=%s AND event_id=%s", (source_id, event_id))
            inbox = cur.fetchone()[0]
            cur.execute(
                "SELECT count(*) FROM genx_reference_receiver_effects "
                "WHERE source_id=%s AND event_id=%s", (source_id, event_id))
            effect = cur.fetchone()[0]
    return inbox, effect


def receiver(mode, source_id, event_id, payload=None, fault=None, env_override=None):
    cmd = [sys.executable, str(RECEIVER), mode,
           "--source-id", source_id, "--event-id", str(event_id)]
    if payload is not None:
        cmd += ["--payload", payload if isinstance(payload, str)
                else json.dumps(payload, sort_keys=True)]
    if fault is not None:
        cmd += ["--fault", fault]
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=20,
        env=env_override if env_override is not None else os.environ.copy(),
        cwd=ROOT,
    )


def state(process):
    assert process.returncode == 0, (
        f"receiver exit {process.returncode}: {process.stderr}")
    return json.loads(process.stdout)["state"]


def committed_outbox(env):
    store, coordinator, _, identities = env
    identity = IdempotencyIdentity(
        tenant_id=uuid4(), client_id=uuid4(), principal_id=uuid4(),
        operation_id="genxSubmitAsyncJob",
        idempotency_key="m214-" + uuid4().hex)
    identities.append(identity)
    owner = "m214-claim-" + uuid4().hex
    record, disposition = store.claim(identity, FP, lease_owner=owner)
    assert disposition == "acquired" and record.lease_token is not None
    payload = {"event": "reference receiver", "context": {"crop": "cotton"}}
    committed = coordinator.commit_claimed_effect(
        identity, FP, owner, record.lease_token,
        {"referenceBusinessFact": True}, payload)
    lease = coordinator.lease_next("m214-dispatch-1", lease_seconds=60)
    assert lease is not None and lease.event_id == committed.event_id
    assert lease.payload == payload
    return committed, lease


def sender_state(env, event_id):
    import psycopg
    with psycopg.connect(env[0].dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT state, attempts FROM genx_reference_outbox WHERE event_id=%s",
                (event_id,))
            return cur.fetchone()


def expire_lease(env, event_id):
    import psycopg
    with psycopg.connect(env[0].dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE genx_reference_outbox "
                "SET lease_expires_at=clock_timestamp()-interval '1 second' "
                "WHERE event_id=%s AND state='leased'", (event_id,))
            assert cur.rowcount == 1


def test_crash_after_receiver_commit_before_reply_and_sender_reconcile(environment):
    src = source(environment)
    committed, first = committed_outbox(environment)
    assert state(receiver("receipt", src, first.event_id)) == "missing"
    crash = receiver(
        "deliver", src, first.event_id, first.payload,
        fault="after_commit_before_reply")
    assert crash.returncode == 86 and crash.stdout == ""
    assert received(environment, src, first.event_id) == (1, 1)
    # Sender has no successful acknowledgment, but receiver independently knows
    # the applied event. This is reconciliation evidence, not automatic ack.
    assert state(receiver("receipt", src, first.event_id)) == "applied"
    assert sender_state(environment, first.event_id) == ("leased", 1)
    expire_lease(environment, first.event_id)
    second = environment[1].lease_next("m214-dispatch-after-restart")
    assert second.event_id == first.event_id
    assert second.lease_token != first.lease_token
    assert second.attempts == 2
    assert state(receiver("deliver", src, second.event_id, second.payload)) == "duplicate"
    assert not environment[1].acknowledge(first.event_id, first.lease_token)
    assert environment[1].acknowledge(second.event_id, second.lease_token)
    assert sender_state(environment, second.event_id) == ("delivered", 2)
    assert state(receiver("receipt", src, second.event_id)) == "applied"
    assert received(environment, src, second.event_id) == (1, 1)
    assert environment[1].lease_next("m214-no-more-work") is None


def test_crash_after_inbox_before_effect_rolls_back_then_recovers(environment):
    src = source(environment)
    committed, first = committed_outbox(environment)
    crash = receiver("deliver", src, first.event_id, first.payload,
                     fault="after_inbox")
    assert crash.returncode == 85
    assert received(environment, src, first.event_id) == (0, 0)
    assert state(receiver("receipt", src, first.event_id)) == "missing"
    assert state(receiver("deliver", src, first.event_id, first.payload)) == "applied"
    assert state(receiver("deliver", src, first.event_id, first.payload)) == "duplicate"
    assert received(environment, src, first.event_id) == (1, 1)
    assert environment[1].acknowledge(first.event_id, first.lease_token)


def test_six_independent_receiver_processes_commit_effect_once(environment):
    src = source(environment)
    committed, first = committed_outbox(environment)
    def deliver(_):
        return receiver("deliver", src, first.event_id, first.payload)
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(deliver, range(6)))
    actual = sorted(state(result) for result in outcomes)
    assert actual == ["applied"] + ["duplicate"] * 5
    assert received(environment, src, first.event_id) == (1, 1)
    assert environment[1].acknowledge(first.event_id, first.lease_token)


def test_changed_payload_same_identity_conflicts_without_reexecution(environment):
    src = source(environment)
    committed, first = committed_outbox(environment)
    assert state(receiver("deliver", src, first.event_id, first.payload)) == "applied"
    altered = dict(first.payload, event="malicious replacement")
    reject = receiver("deliver", src, first.event_id, altered)
    assert reject.returncode == 3
    assert "conflicting event" in reject.stderr
    assert received(environment, src, first.event_id) == (1, 1)
    assert state(receiver("receipt", src, first.event_id)) == "applied"
    assert environment[1].acknowledge(first.event_id, first.lease_token)


def test_same_event_different_source_has_independent_dedup_namespace(environment):
    a, b = source(environment), source(environment)
    event_id = uuid4()
    payload = {"event": "same identifier in two source scopes"}
    assert state(receiver("deliver", a, event_id, payload)) == "applied"
    assert state(receiver("deliver", b, event_id, payload)) == "applied"
    assert state(receiver("deliver", a, event_id, payload)) == "duplicate"
    assert received(environment, a, event_id) == (1, 1)
    assert received(environment, b, event_id) == (1, 1)


def test_orphan_inbox_is_not_falsely_acknowledged(environment):
    import psycopg
    src = source(environment)
    eid = uuid4()
    with psycopg.connect(os.environ["GENX_RECEIVER_DSN"]) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO genx_reference_receiver_inbox "
                "(source_id, event_id, payload) VALUES (%s,%s,%s)",
                (src, eid, psycopg.types.json.Jsonb({"event": "incomplete"})))
    inconsistent = receiver("receipt", src, eid)
    assert inconsistent.returncode == 4
    retry = receiver("deliver", src, eid, {"event": "incomplete"})
    assert retry.returncode == 4
    assert received(environment, src, eid) == (1, 0)


@pytest.mark.parametrize("invalid_payload", [
    '{"duplicated":1,"duplicated":2}',
    '{"value":NaN}',
    '["not", "an", "object"]',
    '{"unterminated":',
])
def test_malformed_delivery_is_rejected_without_inbox_write(environment, invalid_payload):
    src = source(environment)
    eid = uuid4()
    rejected = receiver("deliver", src, eid, invalid_payload)
    assert rejected.returncode == 2
    assert received(environment, src, eid) == (0, 0)


def test_receiver_refuses_unisolated_configuration_and_bad_scope(environment):
    src = source(environment)
    eid = uuid4()
    opt_out = os.environ.copy()
    opt_out.pop("GENX_RECEIVER_TEST_DATABASE_ISOLATED", None)
    assert receiver("receipt", src, eid, env_override=opt_out).returncode == 2
    assert receiver("receipt", "../wrong-scope", eid).returncode == 2
    assert receiver("receipt", src, "not-a-uuid").returncode == 2
    assert state(receiver("receipt", src, eid)) == "missing"

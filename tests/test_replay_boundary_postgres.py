"""Mission 212: reference replay access boundary against disposable PostgreSQL.

These checks rely on *synthetic* trusted authority callbacks and do not
certify any real identity provider or production service.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from brapi_genx.replay_boundary import AccessDenied, ReplayBoundary, VerifiedActor


@pytest.fixture
def isolated_store():
    if (os.environ.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1" or
            not os.environ.get("GENX_IDEMPOTENCY_DSN")):
        pytest.skip("Mission 212 real-db tests need explicitly isolated PostgreSQL")
    import psycopg
    from brapi_genx.idempotency import PostgresIdempotencyStore

    store = PostgresIdempotencyStore(os.environ["GENX_IDEMPOTENCY_DSN"])
    store.migrate()
    created = []
    yield store, created
    # Restrict cleanup to exact test identities. Never call the global purge.
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            for identity in created:
                cur.execute(
                    "DELETE FROM genx_idempotency_records WHERE tenant_id=%s "
                    "AND client_id=%s AND principal_id=%s AND operation_id=%s "
                    "AND idempotency_key=%s", identity.as_tuple())


class ObservedStore:
    def __init__(self, store):
        self.store = store
        self.actions = []

    def claim(self, identity, request_fingerprint):
        self.actions.append(("claim", identity))
        return self.store.claim(identity, request_fingerprint)

    def get(self, identity):
        self.actions.append(("get", identity))
        return self.store.get(identity)


def test_revoked_operation_and_result_permissions_prevent_real_db_access(isolated_store):
    store, cleanup = isolated_store
    observed = ObservedStore(store)
    actor = VerifiedActor(uuid4(), uuid4(), uuid4())
    permissions = {"operation": True, "result": True}
    calls = []

    def authenticate(credential):
        calls.append("authenticate")
        if credential != "valid":
            raise ValueError("untrusted token")
        return actor

    def authorize_operation(current, operation):
        calls.append("operation")
        return permissions["operation"]

    def authorize_result(current, operation):
        calls.append("result")
        return permissions["result"]

    guard = ReplayBoundary(observed, authenticate, authorize_operation, authorize_result)
    operation = "genxSubmitAsyncJob"
    key = "m212-" + str(uuid4())
    identity = guard._check("valid", operation, key)
    cleanup.append(identity)

    first, disposition = guard.claim("valid", operation, key, "m212-fingerprint")
    assert disposition == "acquired"
    store.complete(identity, "m212-fingerprint", first.lease_token, 202,
                   {"private_result": {"trial": "confidential"}},
                   response_headers={"Private": "never-disclose-after-revocation"})
    allowed, disposition = guard.claim("valid", operation, key, "m212-fingerprint")
    assert disposition == "replay"
    assert allowed.response_body["private_result"]["trial"] == "confidential"

    for category in ("operation", "result"):
        permissions[category] = False
        before = len(observed.actions)
        for fp in ("m212-fingerprint", "conflicting-fingerprint"):
            with pytest.raises(AccessDenied, match="request not authorized"):
                guard.claim("valid", operation, key, fp)
        with pytest.raises(AccessDenied, match="request not authorized"):
            guard.get("valid", operation, key)
        with pytest.raises(AccessDenied, match="request not authorized"):
            guard.claim("invalid", operation, key, "m212-fingerprint")
        assert len(observed.actions) == before
        permissions[category] = True

    still_there = store.get(identity)
    assert still_there.response_body["private_result"]["trial"] == "confidential"
    assert still_there.response_headers["Private"] == "never-disclose-after-revocation"
    assert len(calls) >= 15


def test_same_key_but_independent_verified_tenant_and_principal_real_db(isolated_store):
    store, cleanup = isolated_store
    observed = ObservedStore(store)
    a = VerifiedActor(uuid4(), uuid4(), uuid4())
    b = VerifiedActor(uuid4(), a.client_id, a.principal_id)
    c = VerifiedActor(a.tenant_id, a.client_id, uuid4())
    actors = {"a": a, "b": b, "c": c}
    guard = ReplayBoundary(observed, lambda credential: actors[credential],
                           lambda actor, op: True, lambda actor, op: True)
    op, key, fingerprint = "genxSubmitAsyncJob", "m212-"+str(uuid4()), "m212-fp"
    for token in ("a", "b", "c"):
        record, disposition = guard.claim(token, op, key, fingerprint)
        assert disposition == "acquired"
        cleanup.append(record.identity)
        store.complete(record.identity, fingerprint, record.lease_token, 200, {"owner": token})
    for token in ("a", "b", "c"):
        replay, disposition = guard.claim(token, op, key, fingerprint)
        assert disposition == "replay"
        assert replay.response_body == {"owner": token}
    assert len({rec.as_tuple() for rec in cleanup}) == 3

"""Mission 217: conflicting/unverifiable receipt handling and reviewable audits.

Reference-only tests on two disposable PostgreSQL 16 services. The receiver's
local challenge is NOT a production trust mechanism or a signed attestation.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brapi_genx.reference_outbox import CoordinationRejected
from brapi_genx.reference_recovery import ReferenceRecovery
from brapi_genx.reference_receipt_evidence import (
    ReferenceReceiptEvidence, assess_proof, audit_snapshot, reference_digest,
    verify_snapshot,
)

from test_reference_receiver_postgres import environment, source, received
from test_reference_recovery_postgres import add_event, row, review_rows
from test_reference_receiver_http_postgres import bridge, post

EXPORTER = ROOT / "Scripts/reference_recovery_audit.py"


@pytest.fixture
def evidence_context(environment):
    store, outbox, _, identities = environment
    recovery = ReferenceRecovery(outbox, max_attempts=3, base_delay_seconds=2)
    recovery.migrate()
    reviewer = ReferenceReceiptEvidence(recovery)
    reviewer.migrate()
    yield recovery, reviewer
    # Delete evidence child rows before parent reviews, scoped by the unique
    # identities allocated within this fixture. Leave other tests untouched.
    with psycopg.connect(store.dsn) as conn:
        with conn.cursor() as cur:
            for identity in identities:
                stmt = (
                    "SELECT o.event_id FROM genx_reference_outbox o "
                    "JOIN genx_reference_business_effects b "
                    "ON o.effect_id=b.effect_id "
                    "WHERE b.tenant_id=%s AND b.client_id=%s "
                    "AND b.principal_id=%s AND b.operation_id=%s "
                    "AND b.idempotency_key=%s"
                )
                cur.execute(stmt, identity.as_tuple())
                for (event_id,) in cur.fetchall():
                    cur.execute(
                        "DELETE FROM genx_reference_receipt_evidence "
                        "WHERE review_id IN "
                        "(SELECT review_id FROM genx_reference_recovery_reviews "
                        "WHERE event_id=%s)", (event_id,),
                    )
                    cur.execute(
                        "DELETE FROM genx_reference_recovery_reviews "
                        "WHERE event_id=%s", (event_id,),
                    )


def quarantine(environment, recovery, *, code="permanent_rejection"):
    event = add_event(environment)
    outcome = recovery.dispatch_once(
        "m217-poison-worker", lambda _: code,
    )
    assert outcome.event_id == event.event_id
    assert outcome.state == "dead_letter"
    assert row(environment, event.event_id)[0] == "dead_letter"
    return event.event_id


def proof_from_bridge(url, token, src, event_id):
    status, proof = post(url, token, "evidence", src, event_id)
    assert status == 200
    assert set(proof) == {"source_id", "event_id", "state", "payload_digest"}
    return proof


def review(reviewer, event_id, src, proof, *, actor=None):
    actor = actor or uuid4()
    return reviewer.operator_review_verified(
        event_id, actor, source_id=src,
        authorize=lambda who, eid: who == actor and eid == event_id,
        observe_evidence=lambda eid, claimed_src: proof,
    )


def export(environment, event_id, expected=None, env=None):
    cmd = [sys.executable, str(EXPORTER), "--event-id", str(event_id)]
    if expected:
        cmd += ["--expected-sha256", expected]
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=15,
        env=os.environ.copy() if env is None else env, cwd=ROOT,
    )


def test_valid_applied_receipt_requeues_without_implicit_ack(environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with bridge() as (url, token, _):
        with psycopg.connect(environment[0].dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT payload FROM genx_reference_outbox WHERE event_id=%s", (eid,))
                payload = cur.fetchone()[0]
        assert post(url, token, "deliver", src, eid,
                    payload=payload) == (200, {"state": "applied"})
        proof = proof_from_bridge(url, token, src, eid)
        assert proof["state"] == "applied"
        assert proof["payload_digest"] == reference_digest(payload)
        assert review(reviewer, eid, src, proof) == "requeued"
        assert row(environment, eid)[0] == "pending"
        assert received(environment, src, eid) == (1, 1)
        # A fresh redelivery and ACK is mandatory, even with a matched proof.
        outcome = recovery.dispatch_once("m217-dedup-worker", lambda e:
            post(url, token, "deliver", src, e.event_id, payload=e.payload)[1]["state"])
        assert outcome.state == "delivered"
        assert received(environment, src, eid) == (1, 1)

    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    assert snap["record"]["state"] == "delivered"
    assert snap["record"]["reviews"][0]["verification"] == "matched"
    assert snap["record"]["reviews"][0]["decision"] == "requeued"
    serialized = json.dumps(snap)
    assert "m216-notification" not in serialized
    assert "cotton" not in serialized
    assert "disposable-ci" not in serialized
    assert "payload" not in snap["record"]


def test_fresh_missing_receipt_permits_only_requeue(environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with bridge() as (url, token, _):
        proof = proof_from_bridge(url, token, src, eid)
        assert proof["state"] == "missing" and proof["payload_digest"] is None
        assert review(reviewer, eid, src, proof) == "requeued"
        assert row(environment, eid)[0] == "pending"
        assert received(environment, src, eid) == (0, 0)
        snap = audit_snapshot(environment[0].dsn, eid)
        assert snap["record"]["reviews"][0]["verification"] == "missing"
        assert row(environment, eid)[0] != "delivered"
        outcome = recovery.dispatch_once("m217-missing-worker", lambda e:
            post(url, token, "deliver", src, e.event_id, payload=e.payload)[1]["state"])
        assert outcome.state == "delivered"
    assert received(environment, src, eid) == (1, 1)


@pytest.mark.parametrize("mutator", [
    lambda p: dict(p, payload_digest="0" * 64),
    lambda p: dict(p, source_id="another-source"),
    lambda p: dict(p, event_id=str(uuid4())),
    lambda p: dict(p, state="missing"),
])
def test_conflicting_claims_are_held_not_requeued(environment, evidence_context, mutator):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with bridge() as (url, token, _):
        with psycopg.connect(environment[0].dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT payload FROM genx_reference_outbox WHERE event_id=%s", (eid,))
                payload = cur.fetchone()[0]
        assert post(url, token, "deliver", src, eid, payload=payload)[0] == 200
        original = proof_from_bridge(url, token, src, eid)
        claim = mutator(original)
    # A fake missing state with an applied digest is a conflict too.
    assert review(reviewer, eid, src, claim) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    assert received(environment, src, eid) == (1, 1)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert snap["record"]["reviews"][0]["verification"] == "conflict"
    assert snap["record"]["reviews"][0]["decision"] == "held"
    assert verify_snapshot(snap)


@pytest.mark.parametrize("kind", [
    "none", "incomplete", "missing_digest", "unknown_state",
])
def test_unverifiable_claims_never_requeue(environment, evidence_context, kind):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    claim = {
        "none": None,
        "incomplete": {"state": "applied"},
        "missing_digest": {
            "source_id": src, "event_id": str(eid),
            "state": "applied", "payload_digest": "not-a-digest",
        },
        "unknown_state": {
            "source_id": src, "event_id": str(eid),
            "state": "unknown", "payload_digest": None,
        },
    }[kind]
    assert review(reviewer, eid, src, claim) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    snap = audit_snapshot(environment[0].dsn, eid)
    assert snap["record"]["reviews"][0]["verification"] == "unverifiable"
    assert verify_snapshot(snap)


def test_orphan_receiver_inbox_is_inconsistent_and_held(environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with psycopg.connect(os.environ["GENX_RECEIVER_DSN"]) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO genx_reference_receiver_inbox "
                "(source_id,event_id,payload) VALUES (%s,%s,%s)",
                (src, eid, Jsonb({"partially": "written"})),
            )
    with bridge() as (url, token, _):
        proof = proof_from_bridge(url, token, src, eid)
        assert proof["state"] == "inconsistent"
        assert proof["payload_digest"] is None
        assert review(reviewer, eid, src, proof) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    assert received(environment, src, eid) == (1, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert snap["record"]["reviews"][0]["verification"] == "inconsistent"


def test_denied_authority_precedes_evidence_fetch_and_audit_reads(
        environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    observations = []
    for approval in (False, 1, "yes", None):
        with pytest.raises(CoordinationRejected, match="not authorized"):
            reviewer.operator_review_verified(
                eid, uuid4(), source_id=src,
                authorize=lambda *_: approval,
                observe_evidence=lambda *_: observations.append(True),
            )
    assert not observations
    assert review_rows(environment, eid) == []
    assert row(environment, eid)[0] == "dead_letter"


def test_concurrent_review_only_one_requeue_and_atomic_audit(
        environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with bridge() as (url, token, _):
        proof = proof_from_bridge(url, token, src, eid)
    with ThreadPoolExecutor(max_workers=4) as pool:
        def runner(_):
            try:
                return review(reviewer, eid, src, proof)
            except CoordinationRejected:
                return "stale"
        outcomes = list(pool.map(runner, range(4)))
    assert outcomes.count("requeued") == 1
    assert outcomes.count("stale") == 3
    assert row(environment, eid)[0] == "pending"
    snap = audit_snapshot(environment[0].dsn, eid)
    assert len(snap["record"]["reviews"]) == 1
    assert snap["record"]["reviews"][0]["verification"] == "missing"


def test_readonly_export_in_independent_interpreter_and_tamper_detection(
        environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    with bridge() as (url, token, _):
        proof = proof_from_bridge(url, token, src, eid)
    assert review(reviewer, eid, src, proof) == "requeued"
    result_a = export(environment, eid)
    assert result_a.returncode == 0, result_a.stderr
    result_b = export(environment, eid)
    assert result_b.returncode == 0 and result_a.stdout == result_b.stdout
    bundle = json.loads(result_a.stdout)
    assert verify_snapshot(bundle)
    assert export(environment, eid, expected=bundle["sha256"]).returncode == 0
    changed = copy.deepcopy(bundle)
    changed["record"]["reviews"][0]["verification"] = "conflict"
    assert not verify_snapshot(changed)
    changed_digest = copy.deepcopy(bundle)
    changed_digest["sha256"] = "0" * 64
    assert not verify_snapshot(changed_digest)
    assert export(environment, eid, expected="0" * 64).returncode == 4
    assert "GENX_IDEMPOTENCY_DSN" not in result_a.stdout
    assert "m216-notification" not in result_a.stdout
    # No export access when the opt-in for isolated sender is unavailable.
    blocked_env = os.environ.copy()
    blocked_env.pop("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED", None)
    blocked = export(environment, eid, env=blocked_env)
    assert blocked.returncode == 2 and blocked.stdout == ""


def test_export_strictly_event_scoped(environment, evidence_context):
    recovery, reviewer = evidence_context
    a, b = quarantine(environment, recovery), quarantine(environment, recovery)
    src = source(environment)
    with bridge() as (url, token, _):
        claim = proof_from_bridge(url, token, src, a)
    assert review(reviewer, a, src, claim) == "requeued"
    a_blob = export(environment, a)
    b_blob = export(environment, b)
    assert a_blob.returncode == b_blob.returncode == 0
    a_record = json.loads(a_blob.stdout)["record"]
    b_record = json.loads(b_blob.stdout)["record"]
    assert len(a_record["reviews"]) == 1 and len(b_record["reviews"]) == 0
    assert str(b) not in a_blob.stdout and str(a) not in b_blob.stdout


def test_callback_failure_and_unsupported_claim_hold_event(environment, evidence_context):
    recovery, reviewer = evidence_context
    src = source(environment)
    eid = quarantine(environment, recovery)
    assert reviewer.operator_review_verified(
        eid, uuid4(), source_id=src, authorize=lambda *_: True,
        observe_evidence=lambda *_: (_ for _ in ()).throw(TimeoutError()),
    ) == "held"
    snap = audit_snapshot(environment[0].dsn, eid)
    assert snap["record"]["reviews"][0]["verification"] == "unverifiable"
    assert row(environment, eid)[0] == "dead_letter"

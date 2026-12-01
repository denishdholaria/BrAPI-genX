"""Mission 221: demonstrate reachable legacy recovery bypasses in isolated tests.

These are deliberate NEGATIVE examples, not production authorization tests.
They use disposable sender and independent receiver PostgreSQL instances.
"""
from __future__ import annotations

import secrets
import time
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg
import pytest

from brapi_genx.reference_outbox import CoordinationRejected
from brapi_genx.reference_provenance import sign_claim
from brapi_genx.reference_provenance_review import ReferenceProvenanceReview
from brapi_genx.reference_receipt_evidence import (
    ReferenceReceiptEvidence, audit_snapshot, verify_snapshot,
)
from brapi_genx.reference_trust_review import ReferenceTrustBoundaryReview
from test_reference_receiver_postgres import environment, source, received
from test_reference_recovery_postgres import add_event, row
from test_reference_receipt_evidence_postgres import evidence_context


def quarantine(recovery, eid):
    result = recovery.dispatch_once("m221-quarantine", lambda _: "permanent_rejection")
    assert result.event_id == eid
    assert result.state == "dead_letter"


def test_guarded_enrollment_rejection_can_be_bypassed_by_base_class_call(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceTrustBoundaryReview(recovery)
    event = add_event(environment)
    eid, src, rid = event.event_id, source(environment), "m221-receiver"
    with pytest.raises(CoordinationRejected, match="source enrollment denied"):
        reviewer.bind_source(
            eid, src, rid, operator_id=uuid4(),
            authorize_enrollment=lambda *_: False,
        )
    # This call demonstrates Python method resolution, not real permission.
    ReferenceProvenanceReview.bind_source(reviewer, eid, src, rid)
    with psycopg.connect(environment[0].dsn) as conn:
        row_binding = conn.execute(
            "SELECT source_id,receiver_id FROM genx_reference_event_sources "
            "WHERE event_id=%s", (eid,),
        ).fetchone()
    assert row_binding == (src, rid)
    assert received(environment, src, eid) == (0, 0)


def test_inherited_content_only_review_requeues_without_receiver_attestation(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceTrustBoundaryReview(recovery)
    eid, src = add_event(environment).event_id, source(environment)
    quarantine(recovery, eid)
    called = []
    def forged_missing(event, sender):
        called.append((event, sender))
        return {"source_id": sender, "event_id": str(event),
                "state": "missing", "payload_digest": None}
    assert reviewer.operator_review_verified(
        eid, uuid4(), source_id=src,
        authorize=lambda *_: True,
        observe_evidence=forged_missing,
    ) == "requeued"
    assert called == [(eid, src)]
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    record = snap["record"]["reviews"][0]
    assert record["decision"] == "requeued"
    assert record["provenance"] == "legacy_unverified"


def test_base_class_signed_review_bypasses_subclass_guard_without_receiver(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceTrustBoundaryReview(recovery)
    eid, src, rid = add_event(environment).event_id, source(environment), "m221-test-receiver"
    reviewer.bind_source(
        eid, src, rid, operator_id=uuid4(),
        authorize_enrollment=lambda *_: True,
    )
    quarantine(recovery, eid)
    with pytest.raises(CoordinationRejected, match="guarded reference review required"):
        reviewer.operator_review_attested()
    key = secrets.token_bytes(32)
    def fabricated_receipt(event, source_id, receiver_id, challenge):
        return sign_claim({
            "source_id": source_id, "receiver_id": receiver_id,
            "event_id": str(event), "receipt_id": str(uuid4()),
            "challenge": challenge, "state": "missing",
            "payload_digest": None, "issued_at": int(time.time()),
        }, key)
    assert ReferenceProvenanceReview.operator_review_attested(
        reviewer, eid, uuid4(), key=key,
        authorize=lambda *_: True,
        observe_evidence=fabricated_receipt,
    ) == "requeued"
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    assert snap["record"]["reviews"][0]["provenance"] == "verified"
    # Verified here means valid disposable MAC, not receiver identity.
    assert snap["record"]["reviews"][0]["decision"] == "requeued"


def test_independent_raw_recovery_coordinator_requeues_with_synthetic_claim(
        environment, evidence_context):
    recovery, _ = evidence_context
    guarded = ReferenceTrustBoundaryReview(recovery)
    eid, src = add_event(environment).event_id, source(environment)
    quarantine(recovery, eid)
    with pytest.raises(CoordinationRejected, match="guarded reference review required"):
        guarded.operator_review_attested()
    assert recovery.operator_review(
        eid, uuid4(),
        authorize=lambda *_: True,
        observe_receipt=lambda _: "missing",
    ) == "requeued"
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    assert snap["record"]["reviews"][0]["provenance"] == "legacy_unverified"


def test_same_disposable_database_role_can_modify_quarantine_without_review(
        environment, evidence_context):
    recovery, _ = evidence_context
    eid, src = add_event(environment).event_id, source(environment)
    quarantine(recovery, eid)
    assert row(environment, eid)[0] == "dead_letter"
    with psycopg.connect(environment[0].dsn) as conn:
        with conn.cursor() as cur:
            # Deliberate PRIVILEGED SQL write, bypassing every review method.
            # Only the expressly isolated test DB is ever used here.
            cur.execute(
                "UPDATE genx_reference_outbox SET state='pending', attempts=0,"
                " retry_after=NULL,quarantined_at=NULL,last_failure_code=NULL,"
                " lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL"
                " WHERE event_id=%s AND state='dead_letter'", (eid,),
            )
            assert cur.rowcount == 1
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    assert snap["record"]["reviews"] == []
    # This demonstrates no database-role-level guard in the test harness;
    # it does NOT assert privileged production access or a deployed bypass.

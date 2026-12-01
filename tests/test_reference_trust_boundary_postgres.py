"""Mission 219: dual-disposable-PostgreSQL guarded enrollment/receipt tests.

Independent receiver interpreter has only receiver storage and a disposable
shared test key; no claim of authenticated real-world receiver identity.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from brapi_genx.reference_outbox import CoordinationRejected
from brapi_genx.reference_receipt_evidence import (
    audit_snapshot, reference_digest, verify_snapshot,
)
from brapi_genx.reference_trust_boundary import (
    KeyEpoch, KeyRing, enforce_key_separation, make_versioned_witness,
    sign_versioned_receipt, verify_versioned_witness,
)
from brapi_genx.reference_trust_review import ReferenceTrustBoundaryReview
from test_reference_receiver_postgres import environment, source, received
from test_reference_recovery_postgres import add_event, row
from test_reference_receipt_evidence_postgres import evidence_context
from test_reference_receiver_http_postgres import bridge, post

SIGNER = ROOT / "Scripts/reference_receiver_attest.py"


def setup_event(environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceTrustBoundaryReview(recovery)
    eid = add_event(environment).event_id
    src, rid, actor = source(environment), "m219-independent-receiver", uuid4()
    reviewer.bind_source(
        eid, src, rid, operator_id=actor,
        authorize_enrollment=lambda who, event, sender, receiver: (
            who == actor and event == eid and sender == src and receiver == rid
        ),
    )
    outcome = recovery.dispatch_once("m219-quarantine", lambda _: "permanent_rejection")
    assert outcome.event_id == eid and outcome.state == "dead_letter"
    return recovery, reviewer, eid, src, rid


def fresh_epoch(start=None, end=None, revoked_at=None, key_id="rotation-a"):
    now = int(time.time())
    return KeyEpoch(
        key_id, "receipt", secrets.token_bytes(32),
        now - 60 if start is None else start,
        now + 600 if end is None else end,
        revoked_at,
    )


def external_receipt(eid, src, rid, challenge, epoch):
    env = os.environ.copy()
    env["GENX_REFERENCE_RECEIPT_KEY_HEX"] = epoch.secret.hex()
    process = subprocess.run(
        [sys.executable, str(SIGNER), "--source-id", src, "--receiver-id", rid,
         "--event-id", str(eid), "--challenge", challenge,
         "--key-id", epoch.key_id],
        env=env, cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout)


def review(reviewer, eid, keys, callback, clock=None, allowed=True):
    actor = uuid4()
    return reviewer.operator_review_guarded(
        eid, actor, receipt_keys=keys,
        authorize=lambda who, event: allowed and who == actor and event == eid,
        authority_clock=clock if clock is not None else lambda: int(time.time()),
        observe_versioned=callback,
    )


def test_guarded_source_enrollment_denied_before_database_or_receiver(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceTrustBoundaryReview(recovery)
    eid, src = add_event(environment).event_id, source(environment)
    calls = []
    with pytest.raises(CoordinationRejected, match="source enrollment denied"):
        reviewer.bind_source(
            eid, src, "receiver-a", operator_id=uuid4(),
            authorize_enrollment=lambda *_: False,
        )
    with pytest.raises(CoordinationRejected, match="approval required"):
        reviewer.bind_source(eid, src, "receiver-a", operator_id=uuid4())
    with pytest.raises(CoordinationRejected, match="source enrollment denied"):
        reviewer.bind_source(
            eid, src, "receiver-a", operator_id=uuid4(),
            authorize_enrollment=lambda *_: 1,
        )
    with pytest.raises(CoordinationRejected, match="guarded reference review required"):
        reviewer.operator_review_attested()
    # In strict experimental class, denied approval cannot enroll source.
    recovery.dispatch_once("m219-denied", lambda _: "permanent_rejection")
    with pytest.raises(CoordinationRejected, match="source enrollment denied"):
        reviewer.bind_source(
            eid, src, "receiver-a", operator_id=uuid4(),
            authorize_enrollment=lambda *_: False,
        )
    assert row(environment, eid)[0] == "dead_letter"


def test_signed_versioned_receiver_requeues_but_never_acks(
        environment, evidence_context):
    recovery, reviewer, eid, src, rid = setup_event(environment, evidence_context)
    epoch = fresh_epoch()
    keys = KeyRing("receipt", (epoch,))
    assert review(reviewer, eid, keys, lambda e, s, r, c:
                  external_receipt(e, s, r, c, epoch)) == "requeued"
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    snap = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(snap)
    entry = snap["record"]["reviews"][0]
    assert entry["verification"] == "missing"
    assert entry["decision"] == "requeued"
    assert entry["provenance"] == "verified"
    assert "mac" not in json.dumps(snap)
    with bridge() as (url, token, _):
        outcome = recovery.dispatch_once("m219-ack", lambda event:
            post(url, token, "deliver", src, event.event_id,
                 payload=event.payload)[1]["state"])
        assert outcome.state == "delivered"
    assert received(environment, src, eid) == (1, 1)


@pytest.mark.parametrize("scenario", [
    "revoked", "expired_key", "other_key", "clock_skew",
    "clock_rewind", "bad_claim", "bad_scope", "changed_digest",
])
def test_key_clock_scope_and_payload_fail_closed_on_quarantine(
        environment, evidence_context, scenario):
    recovery, reviewer, eid, src, rid = setup_event(environment, evidence_context)
    valid = fresh_epoch()
    now = int(time.time())
    keys = KeyRing("receipt", (valid,))
    callback_called = []
    def cb(e, s, r, c):
        callback_called.append(1)
        claim = external_receipt(e, s, r, c, valid)
        if scenario == "bad_claim":
            return dict(claim, mac="0" * 64)
        fields = {k: v for k, v in claim.items() if k != "mac"}
        if scenario == "bad_scope":
            fields["source_id"] = "forged-source"
        if scenario == "changed_digest":
            fields["state"] = "applied"
            fields["payload_digest"] = "a" * 64
        if scenario in ("bad_scope", "changed_digest"):
            return sign_versioned_receipt(fields_without_key(fields), valid)
        return claim

    def fields_without_key(fields):
        return {k: v for k, v in fields.items() if k != "key_id"}

    clock = lambda: int(time.time())
    if scenario == "revoked":
        keys = KeyRing("receipt", (KeyEpoch(
            valid.key_id, "receipt", valid.secret, valid.valid_from,
            valid.valid_until, now,
        ),))
    elif scenario == "expired_key":
        keys = KeyRing("receipt", (KeyEpoch(
            valid.key_id, "receipt", valid.secret, valid.valid_from, now,
        ),))
    elif scenario == "other_key":
        keys = KeyRing("receipt", (fresh_epoch(key_id="another-key"),))
    elif scenario == "clock_skew":
        clock = lambda: int(time.time()) + 120
    elif scenario == "clock_rewind":
        samples = iter([now, now - 2])
        clock = lambda: next(samples)
    assert review(reviewer, eid, keys, cb, clock=clock) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    assert received(environment, src, eid) == (0, 0)
    if scenario == "clock_skew":
        assert not callback_called
    audit = audit_snapshot(environment[0].dsn, eid)
    assert verify_snapshot(audit)
    assert audit["record"]["reviews"][0]["decision"] == "held"


def test_unauthorized_review_prevents_receipt_fetch(
        environment, evidence_context):
    _, reviewer, eid, src, rid = setup_event(environment, evidence_context)
    calls = []
    keys = KeyRing("receipt", (fresh_epoch(),))
    assert row(environment, eid)[0] == "dead_letter"
    with pytest.raises(CoordinationRejected, match="not authorized"):
        review(reviewer, eid, keys, lambda *_: calls.append(True), allowed=False)
    assert not calls
    assert not audit_snapshot(environment[0].dsn, eid)["record"]["reviews"]


def test_compromised_active_key_can_forge_missing_but_never_ack(
        environment, evidence_context):
    # An intentionally UNDETECTED failure mode of shared symmetric secrets.
    # Demonstrates need for independent key custody and D-22 governance.
    _, reviewer, eid, src, rid = setup_event(environment, evidence_context)
    epoch = fresh_epoch()
    ring = KeyRing("receipt", (epoch,))
    def forged(e, s, r, challenge):
        fields = {
            "source_id": s, "receiver_id": r, "event_id": str(e),
            "receipt_id": str(uuid4()), "challenge": challenge,
            "state": "missing", "payload_digest": None,
            "issued_at": int(time.time()),
        }
        return sign_versioned_receipt(fields, epoch)
    assert review(reviewer, eid, ring, forged) == "requeued"
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    # If declared compromised (synthetic revocation), a fresh quarantine
    # cannot be requeued using that old shared secret.
    # No production compromise detection is asserted by this test.


def test_audit_key_rotation_and_offline_tamper_with_new_public_digest(
        environment, evidence_context):
    _, reviewer, eid, src, rid = setup_event(environment, evidence_context)
    receipt = fresh_epoch()
    assert review(reviewer, eid, KeyRing("receipt", (receipt,)),
                  lambda e, s, r, c: external_receipt(e, s, r, c, receipt)) == "requeued"
    snap = audit_snapshot(environment[0].dsn, eid)
    now = int(time.time())
    audit = KeyEpoch("witness-a", "audit", secrets.token_bytes(32),
                     now - 30, now + 600)
    audit2 = KeyEpoch("witness-b", "audit", secrets.token_bytes(32),
                      now - 30, now + 600)
    audit_ring = KeyRing("audit", (audit, audit2))
    enforce_key_separation(KeyRing("receipt", (receipt,)), audit_ring)
    witness = make_versioned_witness(snap, audit, sealed_at=now)
    assert verify_versioned_witness(snap, witness, audit_ring,
                                    wall_now=now, authority_now=now)
    changed = copy.deepcopy(snap)
    changed["record"]["state"] = "delivered"
    changed["sha256"] = reference_digest(changed["record"])
    assert verify_snapshot(changed)
    assert not verify_versioned_witness(changed, witness, audit_ring,
                                        wall_now=now, authority_now=now)
    assert not verify_versioned_witness(snap, witness,
                                        KeyRing("audit", (audit2,)),
                                        wall_now=now, authority_now=now)
    retired = KeyEpoch(audit.key_id, "audit", audit.secret,
                       audit.valid_from, audit.valid_until, now)
    assert not verify_versioned_witness(snap, witness,
                                        KeyRing("audit", (retired, audit2)),
                                        wall_now=now, authority_now=now)
    assert not verify_versioned_witness(snap, witness, audit_ring,
                                        wall_now=now, authority_now=now + 20)
    # Deliberately demonstrate a compromised ACTIVE witness key:
    # the attacker can reseal rewritten content, even if a prior separately
    # retained witness would have detected the modification.
    forged_witness = make_versioned_witness(changed, audit, sealed_at=now)
    assert verify_versioned_witness(changed, forged_witness, audit_ring,
                                    wall_now=now, authority_now=now)
    assert not verify_versioned_witness(changed, witness, audit_ring,
                                        wall_now=now, authority_now=now)


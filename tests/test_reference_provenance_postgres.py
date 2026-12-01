"""Mission 218: real dual-PostgreSQL reference source-binding/replay controls.

Receiver attestation is a separate interpreter and database; its shared
disposable HMAC key does not establish a production authentication identity.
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

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from brapi_genx.reference_outbox import CoordinationRejected
from brapi_genx.reference_provenance import (
    sign_claim, canonical, make_witness, verify_witness,
)
from brapi_genx.reference_provenance_review import ReferenceProvenanceReview
from brapi_genx.reference_receipt_evidence import (
    audit_snapshot, reference_digest, verify_snapshot,
)
from test_reference_receiver_postgres import environment, source, received
from test_reference_recovery_postgres import add_event, row
from test_reference_receipt_evidence_postgres import evidence_context
from test_reference_receiver_http_postgres import bridge, post

SIGNER = ROOT / "Scripts/reference_receiver_attest.py"
WITNESS = ROOT / "Scripts/reference_audit_witness.py"


def setup_event(environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceProvenanceReview(recovery)
    src, receiver_id = source(environment), "m218-disposable-receiver"
    event = add_event(environment)
    reviewer.bind_source(event.event_id, src, receiver_id)
    result = recovery.dispatch_once("m218-poison-worker", lambda _: "permanent_rejection")
    assert result.event_id == event.event_id and result.state == "dead_letter"
    return recovery, reviewer, src, receiver_id, event.event_id


def attested_receipt(eid, src, receiver_id, challenge, key):
    env = os.environ.copy()
    env["GENX_REFERENCE_RECEIPT_KEY_HEX"] = key.hex()
    result = subprocess.run(
        [sys.executable, str(SIGNER),
         "--source-id", src, "--receiver-id", receiver_id,
         "--event-id", str(eid), "--challenge", challenge],
        capture_output=True, text=True, cwd=ROOT, env=env, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def reviewed(reviewer, eid, key, callback, authorized=True):
    actor = uuid4()
    return reviewer.operator_review_attested(
        eid, actor, key=key,
        authorize=lambda who, event: authorized and who == actor and event == eid,
        observe_evidence=callback,
    )


def test_independent_receiver_scoped_applied_proof_requeues_only(
        environment, evidence_context):
    recovery, reviewer, src, receiver_id, eid = setup_event(
        environment, evidence_context)
    key = secrets.token_bytes(32)
    with psycopg.connect(environment[0].dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT payload FROM genx_reference_outbox WHERE event_id=%s",
                        (eid,))
            payload = cur.fetchone()[0]
    with bridge() as (url, token, _):
        assert post(url, token, "deliver", src, eid, payload=payload) == (
            200, {"state": "applied"})
        assert reviewed(reviewer, eid, key, lambda event, source_id, receiver, nonce:
                        attested_receipt(event, source_id, receiver, nonce, key)) == "requeued"
        snap = audit_snapshot(environment[0].dsn, eid)
        assert verify_snapshot(snap)
        r = snap["record"]["reviews"][0]
        assert (r["provenance"], r["verification"], r["decision"]) == (
            "verified", "matched", "requeued")
        assert r["receiverId"] == receiver_id and r["receiptId"] is not None
        assert "mac" not in json.dumps(snap)
        assert row(environment, eid)[0] == "pending"
        assert received(environment, src, eid) == (1, 1)
        result = recovery.dispatch_once("m218-fresh-ack-worker", lambda e:
            post(url, token, "deliver", src, e.event_id,
                 payload=e.payload)[1]["state"])
        assert result.state == "delivered"
        assert received(environment, src, eid) == (1, 1)


def test_missing_signed_receipt_allows_requeue_not_ack(environment, evidence_context):
    _, reviewer, src, receiver_id, eid = setup_event(
        environment, evidence_context)
    key = secrets.token_bytes(32)
    assert reviewed(reviewer, eid, key, lambda e, s, r, c:
                    attested_receipt(e, s, r, c, key)) == "requeued"
    assert row(environment, eid)[0] == "pending"
    assert received(environment, src, eid) == (0, 0)
    r = audit_snapshot(environment[0].dsn, eid)["record"]["reviews"][0]
    assert r["verification"] == "missing" and r["provenance"] == "verified"


@pytest.mark.parametrize("attack", [
    "wrong_source", "wrong_receiver", "wrong_event", "bad_mac",
    "stale", "future", "wrong_challenge", "malformed",
])
def test_wrong_scope_age_or_mac_cannot_release_quarantine(
        environment, evidence_context, attack):
    _, reviewer, src, receiver_id, eid = setup_event(environment, evidence_context)
    key = secrets.token_bytes(32)
    def attack_callback(event, source_id, receiver, challenge):
        signed = attested_receipt(event, source_id, receiver, challenge, key)
        if attack == "malformed":
            return {"source_id": src}
        if attack == "bad_mac":
            signed["mac"] = "0" * 64
            return signed
        fields = {k: v for k, v in signed.items() if k != "mac"}
        if attack == "wrong_source":
            fields["source_id"] = "another-source"
        elif attack == "wrong_receiver":
            fields["receiver_id"] = "another-receiver"
        elif attack == "wrong_event":
            fields["event_id"] = str(uuid4())
        elif attack == "stale":
            fields["issued_at"] = int(time.time()) - 130
        elif attack == "future":
            fields["issued_at"] = int(time.time()) + 65
        elif attack == "wrong_challenge":
            fields["challenge"] = secrets.token_hex(16)
        return sign_claim(fields, key)
    assert reviewed(reviewer, eid, key, attack_callback) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    review = audit_snapshot(environment[0].dsn, eid)["record"]["reviews"][0]
    assert review["decision"] == "held"
    assert review["verification"] == "unverifiable"
    assert review["provenance"] == {
        "wrong_source": "scope_conflict",
        "wrong_receiver": "scope_conflict",
        "wrong_event": "scope_conflict",
        "bad_mac": "unverifiable",
        "stale": "expired",
        "future": "future",
        "wrong_challenge": "challenge_mismatch",
        "malformed": "unverifiable",
    }[attack]


def test_approval_before_binding_lookup_or_receiver_access(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceProvenanceReview(recovery)
    eid = add_event(environment).event_id
    calls = []
    with pytest.raises(CoordinationRejected, match="not authorized"):
        reviewed(reviewer, eid, secrets.token_bytes(32),
                 lambda *_: calls.append(1), authorized=False)
    assert not calls
    with pytest.raises(CoordinationRejected, match="binding required"):
        reviewed(reviewer, eid, secrets.token_bytes(32),
                 lambda *_: calls.append(1))
    assert not calls
    result = recovery.dispatch_once("m218-unbound", lambda _: "permanent_rejection")
    assert result.event_id == eid
    with pytest.raises(CoordinationRejected, match="enrollment not permitted"):
        reviewer.bind_source(eid, source(environment), "m218-receiver")
    assert row(environment, eid)[0] == "dead_letter"


def test_immutable_event_binding_rejects_source_or_receiver_substitution(
        environment, evidence_context):
    recovery, _ = evidence_context
    reviewer = ReferenceProvenanceReview(recovery)
    eid = add_event(environment).event_id
    src = source(environment)
    reviewer.bind_source(eid, src, "receiver-a")
    reviewer.bind_source(eid, src, "receiver-a")
    with pytest.raises(CoordinationRejected, match="already bound"):
        reviewer.bind_source(eid, src, "receiver-b")
    with pytest.raises(CoordinationRejected, match="already bound"):
        reviewer.bind_source(eid, source(environment), "receiver-a")


def test_receipt_replay_old_challenge_and_reused_receipt_id_hold(
        environment, evidence_context):
    recovery, reviewer, src, receiver_id, eid = setup_event(
        environment, evidence_context)
    key = secrets.token_bytes(32)
    original = []
    def first(event, s, r, challenge):
        claim = attested_receipt(event, s, r, challenge, key)
        original.append(claim)
        return claim
    assert reviewed(reviewer, eid, key, first) == "requeued"
    assert recovery.dispatch_once("m218-second-poison", lambda _: "permanent_rejection").state == "dead_letter"
    assert reviewed(reviewer, eid, key, lambda *_: original[0]) == "held"
    assert row(environment, eid)[0] == "dead_letter"
    def reuse(event, s, r, challenge):
        fields = {k: v for k, v in original[0].items() if k != "mac"}
        fields["challenge"] = challenge
        fields["issued_at"] = int(time.time())
        return sign_claim(fields, key)
    assert reviewed(reviewer, eid, key, reuse) == "held"
    reviews = audit_snapshot(environment[0].dsn, eid)["record"]["reviews"]
    assert [r["provenance"] for r in reviews] == [
        "verified", "challenge_mismatch", "replayed"]
    assert [r["decision"] for r in reviews] == ["requeued", "held", "held"]


def test_detached_witness_offline_detects_rewritten_audit_even_with_new_checksum(
        environment, evidence_context, tmp_path):
    _, reviewer, src, receiver_id, eid = setup_event(
        environment, evidence_context)
    key = secrets.token_bytes(32)
    assert reviewed(reviewer, eid, key, lambda e, s, r, c:
                    attested_receipt(e, s, r, c, key)) == "requeued"
    bundle = audit_snapshot(environment[0].dsn, eid)
    witness_key = secrets.token_bytes(32)
    witness = make_witness(bundle, witness_key)
    assert verify_witness(bundle, witness, witness_key)
    assert not verify_witness(bundle, witness, secrets.token_bytes(32))

    audit_path, witness_path = tmp_path / "audit.json", tmp_path / "witness.json"
    audit_path.write_text(json.dumps(bundle))
    witness_path.write_text(json.dumps(witness))
    env = {**os.environ, "GENX_REFERENCE_AUDIT_WITNESS_KEY_HEX": witness_key.hex()}
    def offline(action):
        return subprocess.run(
            [sys.executable, str(WITNESS), action,
             "--audit", str(audit_path), "--witness", str(witness_path)],
            env=env, cwd=ROOT, capture_output=True, text=True, timeout=15,
        )
    assert offline("verify").returncode == 0
    altered = copy.deepcopy(bundle)
    altered["record"]["state"] = "delivered"
    altered["sha256"] = reference_digest(altered["record"])
    assert verify_snapshot(altered)
    audit_path.write_text(json.dumps(altered))
    assert offline("verify").returncode == 4
    assert not verify_witness(altered, witness, witness_key)
    audit_path.write_text(json.dumps(bundle))
    witness_path.write_text(json.dumps(dict(witness, mac="0" * 64)))
    assert offline("verify").returncode == 4
    env.pop("GENX_REFERENCE_AUDIT_WITNESS_KEY_HEX")
    denied = subprocess.run(
        [sys.executable, str(WITNESS), "verify",
         "--audit", str(audit_path), "--witness", str(witness_path)],
        env=env, cwd=ROOT, capture_output=True, text=True, timeout=15,
    )
    assert denied.returncode == 2

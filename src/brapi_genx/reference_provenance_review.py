"""Mission 218: optional provenance-aware review of quarantined reference events.

Source/receiver scope is pinned BEFORE quarantine in a sender-controlled
reference table, rather than selected by the recovery operator. Keys and
approvals are synthetic test inputs; no production D-22 policy is implied.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import time
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg

from .reference_outbox import CoordinationRejected
from .reference_receipt_evidence import (
    ReferenceReceiptEvidence, ProofAssessment, assess_proof, reference_digest,
)
from .reference_provenance import verify_claim


_ID = re.compile(r"[a-zA-Z0-9_.:-]{1,128}\Z")
_PROOF_FIELDS = ("source_id", "event_id", "state", "payload_digest")


class ReferenceProvenanceReview(ReferenceReceiptEvidence):
    """Stricter opt-in test path, never a replacement for existing reviews."""

    def bind_source(self, event_id: UUID, source_id: str, receiver_id: str) -> None:
        """Pin the exact synthetic receiver namespace before quarantine.

        Caller is a trusted TEST harness enrollment step, not an approved
        tenant-to-service identity registry or authorization boundary.
        """
        if (not isinstance(event_id, UUID)
                or type(source_id) is not str or not _ID.fullmatch(source_id)
                or type(receiver_id) is not str or not _ID.fullmatch(receiver_id)):
            raise ValueError("invalid source binding")
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SELECT state FROM genx_reference_outbox "
                                "WHERE event_id=%s FOR UPDATE", (event_id,))
                    row = cur.fetchone()
                    if row is None or row[0] not in (
                            "pending", "leased", "retry_wait"):
                        raise CoordinationRejected("source enrollment not permitted")
                    cur.execute(
                        "INSERT INTO genx_reference_event_sources "
                        "(event_id,source_id,receiver_id) VALUES (%s,%s,%s) "
                        "ON CONFLICT DO NOTHING",
                        (event_id, source_id, receiver_id),
                    )
                    cur.execute(
                        "SELECT source_id,receiver_id FROM "
                        "genx_reference_event_sources WHERE event_id=%s",
                        (event_id,),
                    )
                    if cur.fetchone() != (source_id, receiver_id):
                        raise CoordinationRejected("source identity already bound")

    def operator_review_attested(
        self, event_id: UUID, operator_id: UUID, *,
        key: bytes,
        authorize: Callable[[UUID, UUID], bool],
        observe_evidence: Callable[[UUID, str, str, str], dict],
    ) -> str:
        """Audited requeue ONLY for a fresh, scoped, one-use synthetic MAC.

        The receiver callback accepts (event, pinned source, pinned receiver,
        fresh challenge). A signed receipt can never acknowledge delivery.
        """
        if not isinstance(event_id, UUID) or not isinstance(operator_id, UUID):
            raise ValueError("UUID event/operator identity required")
        if type(key) is not bytes or len(key) < 32:
            raise ValueError("disposable receipt key of at least 32 bytes required")
        if not callable(authorize) or not callable(observe_evidence):
            raise ValueError("approval and receipt callbacks required")
        try:
            authorized = authorize(operator_id, event_id)
        except Exception:
            authorized = False
        if authorized is not True:
            raise CoordinationRejected("reference operator review not authorized")
        # Sender reads and receiver callback occur ONLY after exact approval.
        with psycopg.connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT source_id,receiver_id FROM "
                    "genx_reference_event_sources WHERE event_id=%s",
                    (event_id,),
                )
                binding = cur.fetchone()
        if binding is None:
            raise CoordinationRejected("event source binding required")
        source_id, receiver_id = binding
        challenge = secrets.token_hex(16)
        try:
            claim = observe_evidence(event_id, source_id, receiver_id, challenge)
        except Exception:
            claim = None

        proof = verify_claim(
            claim, key=key, source_id=source_id, receiver_id=receiver_id,
            event_id=event_id, challenge=challenge, now=int(time.time()),
        )
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT state,payload FROM genx_reference_outbox "
                        "WHERE event_id=%s FOR UPDATE", (event_id,),
                    )
                    record = cur.fetchone()
                    if record is None or record[0] != "dead_letter":
                        raise CoordinationRejected("event not quarantined")
                    cur.execute(
                        "SELECT source_id,receiver_id FROM "
                        "genx_reference_event_sources WHERE event_id=%s "
                        "FOR SHARE", (event_id,),
                    )
                    if cur.fetchone() != binding:
                        raise CoordinationRejected("event source binding changed")
                    expected = reference_digest(record[1])
                    status = proof.status
                    if status == "verified":
                        cur.execute(
                            "SELECT 1 FROM genx_reference_provenance_reviews "
                            "WHERE receipt_id=%s", (proof.receipt_id,),
                        )
                        if cur.fetchone() is not None:
                            status = "replayed"
                    if status == "verified":
                        assessment = assess_proof(
                            {name: claim[name] for name in _PROOF_FIELDS},
                            source_id=source_id, event_id=event_id,
                            expected_digest=expected,
                        )
                    else:
                        assessment = ProofAssessment(
                            "unknown", "unverifiable", None,
                        )
                    decision = ("requeued" if status == "verified" and
                                assessment.verification in ("matched", "missing")
                                else "held")
                    if decision == "requeued":
                        cur.execute(
                            "UPDATE genx_reference_outbox SET state='pending', "
                            "attempts=0,retry_after=NULL,quarantined_at=NULL, "
                            "last_failure_code=NULL,lease_owner=NULL, "
                            "lease_token=NULL,lease_expires_at=NULL "
                            "WHERE event_id=%s AND state='dead_letter'",
                            (event_id,),
                        )
                        if cur.rowcount != 1:
                            raise CoordinationRejected("lost quarantined state")
                    review_id = uuid4()
                    reason = ("operator_review" if decision == "requeued"
                              else "receiver_unavailable" if
                              assessment.verification == "unverifiable"
                              else "inconsistent_receipt")
                    cur.execute(
                        "INSERT INTO genx_reference_recovery_reviews "
                        "(review_id,event_id,operator_id,receipt_state,"
                        "decision,reason_code) VALUES (%s,%s,%s,%s,%s,%s)",
                        (review_id, event_id, operator_id,
                         assessment.receipt_state, decision, reason),
                    )
                    cur.execute(
                        "INSERT INTO genx_reference_receipt_evidence "
                        "(review_id,source_id,expected_digest,observed_digest,"
                        "verification) VALUES (%s,%s,%s,%s,%s)",
                        (review_id, source_id, expected,
                         assessment.observed_digest, assessment.verification),
                    )
                    cur.execute(
                        "INSERT INTO genx_reference_provenance_reviews "
                        "(review_id,receiver_id,status,receipt_id,issued_at,"
                        "challenge_digest) VALUES (%s,%s,%s,%s,%s,%s)",
                        (review_id, receiver_id, status,
                         proof.receipt_id if status == "verified" else None,
                         proof.issued_at if status == "verified" else None,
                         hashlib.sha256(challenge.encode("ascii")).hexdigest()),
                    )
                    return decision

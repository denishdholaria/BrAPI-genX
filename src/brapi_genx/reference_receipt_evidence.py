"""Mission 217: scoped receiver-claim review and deterministic audit snapshots.

All evidence is deliberately NON-NORMATIVE and NON-ATTESTED: a local,
unauthenticated reference response can be malformed, conflicting or forged.
Neither a SHA-256 content digest nor a self-hash establishes receiver trust.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg

from .reference_outbox import CoordinationRejected
from .reference_recovery import ReferenceRecovery


_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_SOURCE = re.compile(r"[a-zA-Z0-9_.:-]{1,128}\Z")
_STATES = frozenset(("applied", "missing", "unknown", "inconsistent"))
_REQUEUE = frozenset(("matched", "missing"))


def _canonical_json(value: Any) -> bytes:
    # This is only a project-local test representation; it is NOT the
    # standardized JSON Canonicalization Scheme.
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def reference_digest(payload: Any) -> str:
    """Local structured JSON digest, never a signature/attestation."""
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


@dataclass(frozen=True)
class ProofAssessment:
    receipt_state: str
    verification: str
    observed_digest: str | None


def assess_proof(
    proof: Any, *,
    source_id: str, event_id: UUID, expected_digest: str,
) -> ProofAssessment:
    """Reject wrong identity/content and unverifiable claims conservatively."""
    if not isinstance(proof, dict) or set(proof) != {
        "source_id", "event_id", "state", "payload_digest",
    }:
        return ProofAssessment("unknown", "unverifiable", None)

    raw_state, raw_digest = proof["state"], proof["payload_digest"]
    state = raw_state if type(raw_state) is str and raw_state in _STATES else "unknown"
    digest = raw_digest if (
        type(raw_digest) is str and _DIGEST.fullmatch(raw_digest)
    ) else None

    if (type(proof["source_id"]) is not str or proof["source_id"] != source_id
            or type(proof["event_id"]) is not str
            or proof["event_id"] != str(event_id)):
        return ProofAssessment(state, "conflict", digest)
    if state == "inconsistent":
        return ProofAssessment(state, "inconsistent", digest)
    if state == "applied":
        if digest is None:
            return ProofAssessment(state, "unverifiable", None)
        return ProofAssessment(state, "matched" if digest == expected_digest
                               else "conflict", digest)
    if state == "missing":
        if raw_digest is not None:
            return ProofAssessment(state, "conflict", digest)
        return ProofAssessment(state, "missing", None)
    return ProofAssessment("unknown", "unverifiable", digest)


def _isolated_sender(dsn: str) -> None:
    if (type(dsn) is not str or not dsn
            or os.environ.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
            or os.environ.get("GENX_IDEMPOTENCY_DSN") != dsn):
        raise ValueError("receipt audit requires the isolated sender test database")


class ReferenceReceiptEvidence:
    """Experimental evidence-aware manual review, NOT a D-22 policy.

    Authorization is a caller-supplied synthetic callback, not trustworthy
    service identity. The receipt claim is compared to the durable sender
    event inside a PostgreSQL transaction, but has no signed provenance.
    """

    def __init__(self, recovery: ReferenceRecovery):
        if not isinstance(recovery, ReferenceRecovery):
            raise TypeError("reference bounded recovery required")
        _isolated_sender(recovery.dsn)
        self.dsn = recovery.dsn

    def migrate(self) -> None:
        sql = (Path(__file__).resolve().parents[2] /
               "migrations/0005_reference_receipt_evidence.sql").read_text()
        with psycopg.connect(self.dsn) as conn:
            conn.execute(sql)
            conn.execute((Path(__file__).resolve().parents[2] /
                          "migrations/0006_reference_receipt_provenance.sql").read_text())

    def operator_review_verified(
        self,
        event_id: UUID,
        operator_id: UUID,
        *,
        source_id: str,
        authorize: Callable[[UUID, UUID], bool],
        observe_evidence: Callable[[UUID, str], dict],
    ) -> str:
        if not isinstance(event_id, UUID) or not isinstance(operator_id, UUID):
            raise ValueError("UUID event/operator identity required")
        if type(source_id) is not str or not _SOURCE.fullmatch(source_id):
            raise ValueError("invalid reference source identity")
        if not callable(authorize) or not callable(observe_evidence):
            raise ValueError("authorization and evidence callbacks required")
        # No sender database query or receiver callback before approval.
        try:
            approved = authorize(operator_id, event_id)
        except Exception:
            approved = False
        if approved is not True:
            raise CoordinationRejected("reference operator review not authorized")

        try:
            claim = observe_evidence(event_id, source_id)
        except Exception:
            claim = None
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT state, payload FROM genx_reference_outbox "
                        "WHERE event_id=%s FOR UPDATE",
                        (event_id,),
                    )
                    record = cur.fetchone()
                    if record is None or record[0] != "dead_letter":
                        raise CoordinationRejected("event not quarantined")
                    expected = reference_digest(record[1])
                    assessment = assess_proof(
                        claim, source_id=source_id, event_id=event_id,
                        expected_digest=expected,
                    )
                    decision = ("requeued" if assessment.verification in _REQUEUE
                                else "held")
                    if decision == "requeued":
                        cur.execute(
                            "UPDATE genx_reference_outbox SET state='pending',"
                            " attempts=0, retry_after=NULL, quarantined_at=NULL,"
                            " last_failure_code=NULL, lease_owner=NULL,"
                            " lease_token=NULL, lease_expires_at=NULL"
                            " WHERE event_id=%s AND state='dead_letter'",
                            (event_id,),
                        )
                        if cur.rowcount != 1:
                            raise CoordinationRejected("lost quarantined state")

                    review_id = uuid4()
                    reason = ("operator_review" if decision == "requeued" else
                              "receiver_unavailable" if
                              assessment.verification == "unverifiable" else
                              "inconsistent_receipt")
                    cur.execute(
                        "INSERT INTO genx_reference_recovery_reviews"
                        " (review_id,event_id,operator_id,receipt_state,"
                        " decision,reason_code) VALUES (%s,%s,%s,%s,%s,%s)",
                        (review_id, event_id, operator_id,
                         assessment.receipt_state, decision, reason),
                    )
                    cur.execute(
                        "INSERT INTO genx_reference_receipt_evidence"
                        " (review_id,source_id,expected_digest,observed_digest,"
                        " verification) VALUES (%s,%s,%s,%s,%s)",
                        (review_id, source_id, expected,
                         assessment.observed_digest, assessment.verification),
                    )
                    return decision


def audit_snapshot(dsn: str, event_id: UUID) -> dict:
    """Read only a single synthetic event: no receiver/sender credentials.

    The snapshot's checksum detects accidental edits *against a previously
    retained checksum*. A reviewer MUST keep and secure that checksum
    separately to detect a party that can rewrite the database AND export.
    """
    _isolated_sender(dsn)
    if not isinstance(event_id, UUID):
        raise ValueError("event identity must be UUID")
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT state, attempts, last_failure_code, quarantined_at,"
                " payload FROM genx_reference_outbox WHERE event_id=%s",
                (event_id,),
            )
            outbox = cur.fetchone()
            if outbox is None:
                raise LookupError("event not found")
            cur.execute(
                "SELECT r.review_id,r.operator_id,r.receipt_state,"
                " r.decision,r.reason_code,r.reviewed_at,"
                " e.source_id,e.expected_digest,e.observed_digest,e.verification,"
                " p.receiver_id,p.status,p.receipt_id,p.issued_at,p.challenge_digest"
                " FROM genx_reference_recovery_reviews r"
                " LEFT JOIN genx_reference_receipt_evidence e"
                " ON e.review_id=r.review_id"
                " LEFT JOIN genx_reference_provenance_reviews p"
                " ON p.review_id=r.review_id"
                " WHERE r.event_id=%s"
                " ORDER BY r.reviewed_at,r.review_id",
                (event_id,),
            )
            rows = cur.fetchall()

    reviews = []
    for r in rows:
        reviews.append({
            "reviewId": str(r[0]),
            "operatorId": str(r[1]),
            "receiptState": r[2],
            "decision": r[3],
            "reasonCode": r[4],
            "reviewedAt": r[5].isoformat(),
            "sourceId": r[6],
            "expectedDigest": r[7],
            "observedDigest": r[8],
            "verification": r[9] if r[9] is not None else "legacy_unverified",
            "receiverId": r[10],
            "provenance": r[11] if r[11] is not None else "legacy_unverified",
            "receiptId": str(r[12]) if r[12] is not None else None,
            "issuedAt": r[13],
            "challengeDigest": r[14],
        })
    record = {
        "schema": "genx-reference-audit-v1",
        "eventId": str(event_id),
        "state": outbox[0],
        "attempts": outbox[1],
        "lastFailureCode": outbox[2],
        "quarantinedAt": (outbox[3].isoformat() if outbox[3] else None),
        "payloadDigest": reference_digest(outbox[4]),
        "reviews": reviews,
    }
    return {
        "record": record,
        "sha256": hashlib.sha256(_canonical_json(record)).hexdigest(),
    }


def verify_snapshot(bundle: Any) -> bool:
    """Structural and digest check; does not establish trusted provenance."""
    if not isinstance(bundle, dict) or set(bundle) != {"record", "sha256"}:
        return False
    record, digest = bundle["record"], bundle["sha256"]
    if (not isinstance(record, dict)
            or record.get("schema") != "genx-reference-audit-v1"
            or type(digest) is not str or not _DIGEST.fullmatch(digest)
            or not isinstance(record.get("reviews"), list)):
        return False
    try:
        if reference_digest(record) != digest:
            return False
    except (TypeError, ValueError, OverflowError):
        return False
    for r in record["reviews"]:
        if not isinstance(r, dict):
            return False
        verification = r.get("verification")
        provenance = r.get("provenance", "legacy_unverified")
        if provenance != "legacy_unverified":
            if provenance not in (
                    "verified", "unverifiable", "scope_conflict",
                    "challenge_mismatch", "expired", "future", "replayed"):
                return False
            if (type(r.get("receiverId")) is not str
                    or type(r.get("challengeDigest")) is not str
                    or not _DIGEST.fullmatch(r["challengeDigest"])):
                return False
            if provenance != "verified" and (
                    verification != "unverifiable" or r.get("decision") != "held"
                    or r.get("receiptId") is not None
                    or r.get("issuedAt") is not None):
                return False
            if provenance == "verified" and (
                    type(r.get("receiptId")) is not str
                    or type(r.get("issuedAt")) is not int):
                return False
        if verification in ("matched", "missing"):
            if r.get("decision") != "requeued":
                return False
        elif verification in ("conflict", "inconsistent", "unverifiable"):
            if r.get("decision") != "held":
                return False
        elif verification != "legacy_unverified":
            return False
    return True

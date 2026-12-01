"""Mission 218: opt-in, test-only receipt provenance and offline audit witness.

Keys are disposable shared test secrets. HMAC proves possession of a configured
key, NOT receiver identity, operator authorization, tenant ownership, a
production trust anchor or ratification of Decision D-22.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from typing import Any
from uuid import UUID

_FIELDS = frozenset({
    "source_id", "receiver_id", "event_id", "state", "payload_digest",
    "receipt_id", "challenge", "issued_at",
})
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")
_ID = re.compile(r"[a-zA-Z0-9_.:-]{1,128}\Z")
_STATES = frozenset(("applied", "missing", "unknown", "inconsistent"))
_DOMAIN = b"genx-disposable-receipt-v1\n"
_WITNESS_DOMAIN = b"genx-disposable-audit-witness-v1\n"


def _key(key: bytes) -> bytes:
    if type(key) is not bytes or len(key) < 32:
        raise ValueError("independent disposable key of at least 32 bytes required")
    return key


def canonical(value: Any) -> bytes:
    # Reference-only JSON representation, NOT RFC 8785/JCS or a GenX profile.
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sign_claim(fields: dict, key: bytes) -> dict:
    """Construct an illustrative MAC, never a service-issued identity token."""
    _key(key)
    if type(fields) is not dict or set(fields) != _FIELDS:
        raise ValueError("incorrect receipt fields")
    body = canonical(fields)
    return {**fields, "mac": hmac.new(key, _DOMAIN + body, hashlib.sha256).hexdigest()}


@dataclass(frozen=True)
class Provenance:
    status: str
    receipt_id: UUID | None = None
    issued_at: int | None = None


def verify_claim(
    claim: Any, *, key: bytes, source_id: str, receiver_id: str,
    event_id: UUID, challenge: str, now: int, max_age: int = 120,
    future_skew: int = 10,
) -> Provenance:
    """Fail closed on signature, scope, challenge and finite replay window."""
    _key(key)
    if (type(now) is not int or type(max_age) is not int
            or type(future_skew) is not int or max_age < 1 or max_age > 3600
            or future_skew < 0 or future_skew > 60):
        raise ValueError("invalid test clock or replay window")
    if (type(claim) is not dict or set(claim) != _FIELDS | {"mac"}
            or type(claim.get("mac")) is not str
            or not _HEX.fullmatch(claim["mac"])):
        return Provenance("unverifiable")
    fields = {k: claim[k] for k in _FIELDS}
    if (any(type(fields[k]) is not str or not _ID.fullmatch(fields[k])
            for k in ("source_id", "receiver_id"))
            or type(fields["event_id"]) is not str
            or type(fields["receipt_id"]) is not str
            or type(fields["challenge"]) is not str
            or not _NONCE.fullmatch(fields["challenge"])
            or type(fields["state"]) is not str
            or fields["state"] not in _STATES
            or (fields["payload_digest"] is not None and (
                type(fields["payload_digest"]) is not str
                or not _HEX.fullmatch(fields["payload_digest"])))
            or type(fields["issued_at"]) is not int
            or not 0 < fields["issued_at"] < 2 ** 63):
        return Provenance("unverifiable")
    try:
        receipt_id = UUID(fields["receipt_id"])
    except (ValueError, AttributeError):
        return Provenance("unverifiable")
    if str(receipt_id) != fields["receipt_id"]:
        return Provenance("unverifiable")
    expected_mac = hmac.new(key, _DOMAIN + canonical(fields),
                            hashlib.sha256).hexdigest()
    if not hmac.compare_digest(claim["mac"], expected_mac):
        return Provenance("unverifiable")
    if (fields["source_id"] != source_id
            or fields["receiver_id"] != receiver_id
            or fields["event_id"] != str(event_id)):
        return Provenance("scope_conflict")
    if fields["challenge"] != challenge:
        return Provenance("challenge_mismatch")
    age = now - fields["issued_at"]
    if age > max_age:
        return Provenance("expired")
    if age < -future_skew:
        return Provenance("future")
    return Provenance("verified", receipt_id, fields["issued_at"])


def make_witness(bundle: dict, key: bytes) -> dict:
    """Sign an externally retained checkpoint; database is not consulted."""
    _key(key)
    from .reference_receipt_evidence import verify_snapshot
    if not verify_snapshot(bundle):
        raise ValueError("invalid reference audit bundle")
    record = bundle["record"]
    body = {
        "schema": "genx-reference-audit-witness-v1",
        "eventId": record["eventId"],
        "auditSha256": bundle["sha256"],
    }
    return {**body, "mac": hmac.new(
        key, _WITNESS_DOMAIN + canonical(body), hashlib.sha256,
    ).hexdigest()}


def verify_witness(bundle: Any, witness: Any, key: bytes) -> bool:
    """Offline check of both audit contents and separately stored witness."""
    _key(key)
    from .reference_receipt_evidence import verify_snapshot
    if (not verify_snapshot(bundle) or type(witness) is not dict
            or set(witness) != {"schema", "eventId", "auditSha256", "mac"}
            or witness["schema"] != "genx-reference-audit-witness-v1"
            or witness["eventId"] != bundle["record"]["eventId"]
            or witness["auditSha256"] != bundle["sha256"]
            or type(witness["mac"]) is not str
            or not _HEX.fullmatch(witness["mac"])):
        return False
    body = {k: witness[k] for k in ("schema", "eventId", "auditSha256")}
    mac = hmac.new(key, _WITNESS_DOMAIN + canonical(body),
                   hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, witness["mac"])

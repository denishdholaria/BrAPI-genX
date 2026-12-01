"""Mission 219: narrowly scoped, opt-in reference trust-boundary experiments.

The key registry and time authority are caller-controlled test objects.
No issuer, principal binding, revocation distribution, secure clock, or
production authentication/authorization protocol is established.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import re
from typing import Any
from uuid import UUID

from .reference_provenance import (
    Provenance, _FIELDS, _HEX, _key, _DOMAIN, canonical, verify_claim,
)

_KEY_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}\Z")
_SIGN_DOMAIN = b"genx-disposable-receipt-rotating-v1\n"
_WITNESS_DOMAIN = b"genx-disposable-audit-rotating-v1\n"


@dataclass(frozen=True)
class KeyEpoch:
    """Caller-injected key epoch; secrets must never be stored in SQL."""
    key_id: str
    purpose: str
    secret: bytes
    valid_from: int
    valid_until: int
    revoked_at: int | None = None

    def __post_init__(self) -> None:
        if (type(self.key_id) is not str or not _KEY_ID.fullmatch(self.key_id)
                or self.purpose not in ("receipt", "audit")
                or type(self.purpose) is not str
                or type(self.valid_from) is not int
                or type(self.valid_until) is not int
                or self.valid_from < 1 or self.valid_until <= self.valid_from
                or self.valid_until >= 2 ** 63
                or (self.revoked_at is not None and (
                    type(self.revoked_at) is not int or self.revoked_at < 1))):
            raise ValueError("invalid disposable key epoch")
        _key(self.secret)


class KeyRing:
    def __init__(self, purpose: str, epochs: tuple[KeyEpoch, ...]):
        if purpose not in ("receipt", "audit") or type(purpose) is not str:
            raise ValueError("invalid reference key purpose")
        if type(epochs) is not tuple or not epochs:
            raise ValueError("nonempty immutable key epoch sequence required")
        if any(type(e) is not KeyEpoch or e.purpose != purpose for e in epochs):
            raise ValueError("key epoch purpose mismatch")
        if len({e.key_id for e in epochs}) != len(epochs):
            raise ValueError("duplicate key identifiers")
        self.purpose = purpose
        self.epochs = {e.key_id: e for e in epochs}

    def selected_epoch(self, key_id: str, *, now: int, issued_at: int) -> tuple[str, KeyEpoch | None]:
        if type(key_id) is not str or not _KEY_ID.fullmatch(key_id):
            return "unknown_key", None
        epoch = self.epochs.get(key_id)
        if epoch is None:
            return "unknown_key", None
        if (epoch.revoked_at is not None
                and (now >= epoch.revoked_at or issued_at >= epoch.revoked_at)):
            return "revoked_key", None
        if now < epoch.valid_from or now >= epoch.valid_until:
            return "inactive_key", None
        if issued_at < epoch.valid_from or issued_at >= epoch.valid_until:
            return "inactive_key", None
        return "active", epoch


def clock_consistent(wall_now: Any, authority_now: Any, *, tolerance: int = 10) -> bool:
    """Two test clock samples, NOT a trusted external time authority."""
    return (type(wall_now) is int and type(authority_now) is int
            and 1 < wall_now < 2 ** 63 and 1 < authority_now < 2 ** 63
            and type(tolerance) is int and 0 <= tolerance <= 30
            and abs(wall_now - authority_now) <= tolerance)


def sign_versioned_receipt(fields: dict, epoch: KeyEpoch) -> dict:
    if epoch.purpose != "receipt" or type(fields) is not dict or set(fields) != _FIELDS:
        raise ValueError("invalid versioned receipt")
    unsigned = {**fields, "key_id": epoch.key_id}
    return {**unsigned, "mac": hmac.new(
        epoch.secret, _SIGN_DOMAIN + canonical(unsigned), hashlib.sha256,
    ).hexdigest()}


def verify_versioned_receipt(
    claim: Any, *, ring: KeyRing, source_id: str, receiver_id: str,
    event_id: UUID, challenge: str, wall_now: int, authority_now: int,
) -> Provenance:
    """Select ONLY the preconfigured epoch, reject drift and stale or revoked keys."""
    if not isinstance(ring, KeyRing) or ring.purpose != "receipt":
        raise ValueError("receipt-purpose key ring required")
    if not clock_consistent(wall_now, authority_now):
        return Provenance("clock_untrusted")
    if (type(claim) is not dict or set(claim) != _FIELDS | {"key_id", "mac"}
            or type(claim.get("mac")) is not str or not _HEX.fullmatch(claim["mac"])
            or type(claim.get("issued_at")) is not int):
        return Provenance("unverifiable")
    status, epoch = ring.selected_epoch(
        claim["key_id"], now=authority_now, issued_at=claim["issued_at"],
    )
    if status != "active":
        return Provenance(status)
    unsigned = {k: claim[k] for k in claim if k != "mac"}
    try:
        expected = hmac.new(epoch.secret, _SIGN_DOMAIN + canonical(unsigned),
                            hashlib.sha256).hexdigest()
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        return Provenance("unverifiable")
    if not hmac.compare_digest(expected, claim["mac"]):
        return Provenance("unverifiable")
    # Reuse strict V1 envelope validation only after V2 signature verification:
    # the test-only bridge re-MACs the already verified original fields.
    fields = {k: claim[k] for k in _FIELDS}
    ephemeral = {**fields, "mac": hmac.new(
        epoch.secret, _DOMAIN + canonical(fields), hashlib.sha256,
    ).hexdigest()}
    return verify_claim(
        ephemeral, key=epoch.secret, source_id=source_id,
        receiver_id=receiver_id, event_id=event_id, challenge=challenge,
        now=authority_now,
    )


def enforce_key_separation(receipt_ring: KeyRing, audit_ring: KeyRing) -> None:
    if (not isinstance(receipt_ring, KeyRing) or receipt_ring.purpose != "receipt"
            or not isinstance(audit_ring, KeyRing) or audit_ring.purpose != "audit"):
        raise ValueError("independent receipt/audit key rings required")
    if any(hmac.compare_digest(receipt.secret, audit.secret)
           for receipt in receipt_ring.epochs.values()
           for audit in audit_ring.epochs.values()):
        raise ValueError("receipt and audit witness keys must remain distinct")


def make_versioned_witness(bundle: dict, epoch: KeyEpoch, *, sealed_at: int) -> dict:
    from .reference_receipt_evidence import verify_snapshot
    if (epoch.purpose != "audit" or type(sealed_at) is not int
            or sealed_at < epoch.valid_from or sealed_at >= epoch.valid_until
            or epoch.revoked_at is not None and sealed_at >= epoch.revoked_at
            or not verify_snapshot(bundle)):
        raise ValueError("invalid reference witness or key epoch")
    body = {
        "schema": "genx-reference-audit-rotating-v1",
        "eventId": bundle["record"]["eventId"],
        "auditSha256": bundle["sha256"],
        "keyId": epoch.key_id,
        "sealedAt": sealed_at,
    }
    return {**body, "mac": hmac.new(
        epoch.secret, _WITNESS_DOMAIN + canonical(body), hashlib.sha256,
    ).hexdigest()}


def verify_versioned_witness(bundle: Any, witness: Any, ring: KeyRing, *,
                             wall_now: int, authority_now: int) -> bool:
    from .reference_receipt_evidence import verify_snapshot
    if not isinstance(ring, KeyRing) or ring.purpose != "audit":
        raise ValueError("audit-purpose key ring required")
    if (not clock_consistent(wall_now, authority_now)
            or not verify_snapshot(bundle) or type(witness) is not dict
            or set(witness) != {"schema", "eventId", "auditSha256",
                                "keyId", "sealedAt", "mac"}
            or witness["schema"] != "genx-reference-audit-rotating-v1"
            or witness["eventId"] != bundle["record"]["eventId"]
            or witness["auditSha256"] != bundle["sha256"]
            or type(witness["mac"]) is not str or not _HEX.fullmatch(witness["mac"])
            or type(witness["sealedAt"]) is not int):
        return False
    status, epoch = ring.selected_epoch(witness["keyId"], now=authority_now,
                                       issued_at=witness["sealedAt"])
    if status != "active":
        return False
    body = {k: witness[k] for k in ("schema", "eventId", "auditSha256",
                                   "keyId", "sealedAt")}
    expected = hmac.new(epoch.secret, _WITNESS_DOMAIN + canonical(body),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, witness["mac"])

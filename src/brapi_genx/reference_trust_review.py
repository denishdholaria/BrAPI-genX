"""Mission 219: opt-in guarded review adapter for synthetic key/clock threats.

Never a service-wide security boundary: inherited earlier review paths
remain directly callable, and authorization/clock callbacks are synthetic.
"""
from __future__ import annotations

import secrets
import time
from typing import Any, Callable
from uuid import UUID

from .reference_outbox import CoordinationRejected
from .reference_provenance import _FIELDS, sign_claim
from .reference_provenance_review import ReferenceProvenanceReview
from .reference_trust_boundary import (
    KeyRing, clock_consistent, verify_versioned_receipt,
)


class ReferenceTrustBoundaryReview(ReferenceProvenanceReview):
    """Guarded opt-in path. Existing Mission 218 API remains unmodified."""

    def bind_source(
        self, event_id: UUID, source_id: str, receiver_id: str, *,
        operator_id: UUID | None = None,
        authorize_enrollment: Callable[[UUID, UUID, str, str], bool] | None = None,
    ) -> None:
        # Enrollment approval precedes EVERY sender database query.
        if not isinstance(event_id, UUID) or not isinstance(operator_id, UUID):
            raise CoordinationRejected("reference enrollment identity required")
        if not callable(authorize_enrollment):
            raise CoordinationRejected("reference enrollment approval required")
        try:
            approved = authorize_enrollment(
                operator_id, event_id, source_id, receiver_id,
            )
        except Exception:
            approved = False
        if approved is not True:
            raise CoordinationRejected("reference source enrollment denied")
        return super().bind_source(event_id, source_id, receiver_id)

    def operator_review_attested(self, *args, **kwargs) -> str:
        # Reject accidental use of the legacy V1 direct method on this subclass.
        raise CoordinationRejected("guarded reference review required")

    def operator_review_guarded(
        self, event_id: UUID, operator_id: UUID, *,
        receipt_keys: KeyRing,
        authorize: Callable[[UUID, UUID], bool],
        authority_clock: Callable[[], int],
        observe_versioned: Callable[[UUID, str, str, str], dict],
    ) -> str:
        if (not isinstance(receipt_keys, KeyRing)
                or receipt_keys.purpose != "receipt"
                or not callable(authorize) or not callable(authority_clock)
                or not callable(observe_versioned)):
            raise ValueError("complete synthetic trust inputs required")

        # A per-review ephemeral MAC is an internal adapter to the existing
        # transactional receipt-review/audit code. It NEVER authorizes a
        # receiver: a V2 receipt must first pass the independent key ring.
        ephemeral_key = secrets.token_bytes(32)

        def observe(event: UUID, source: str, receiver: str, challenge: str):
            try:
                wall_start = int(time.time())
                reference_start = authority_clock()
                if not clock_consistent(wall_start, reference_start):
                    return None  # Fail closed BEFORE reading receiver.
                receipt = observe_versioned(event, source, receiver, challenge)
                wall_end = int(time.time())
                reference_end = authority_clock()
                if (not clock_consistent(wall_end, reference_end)
                        or reference_end < reference_start):
                    return None  # Clock rollback or divergent time source.
                proof = verify_versioned_receipt(
                    receipt, ring=receipt_keys, source_id=source,
                    receiver_id=receiver, event_id=event, challenge=challenge,
                    wall_now=wall_end, authority_now=reference_end,
                )
                if proof.status != "verified":
                    return None
                # Preserve V2 receipt id, time, scope and digest; only
                # project already validated evidence to the existing
                # transactional reference evidence storage path.
                fields = {key: receipt[key] for key in _FIELDS}
                return sign_claim(fields, ephemeral_key)
            except Exception:
                return None

        return super().operator_review_attested(
            event_id, operator_id, key=ephemeral_key,
            authorize=authorize, observe_evidence=observe,
        )

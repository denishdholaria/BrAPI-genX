"""D-24/D-25 reference-only, fail-closed replay access boundary.

This is an application *integration example*, not a D-22 identity or
permission policy. Every authentication and authorization callback MUST come
from a separately trusted service. The raw store remains unprotected if used
directly; deployment integration and independent evaluation are still needed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol
from uuid import UUID


class AccessDenied(PermissionError):
    """Uniform denial with no stored-record existence or policy detail."""

    def __init__(self) -> None:
        super().__init__("request not authorized")


@dataclass(frozen=True)
class VerifiedActor:
    """Identity assertions provided by an external trusted authenticator."""

    tenant_id: UUID
    client_id: UUID
    principal_id: UUID


@dataclass(frozen=True)
class BoundIdentity:
    """Store-compatible idempotency namespace derived only from verified actor."""

    tenant_id: UUID
    client_id: UUID
    principal_id: UUID
    operation_id: str
    idempotency_key: str

    def as_tuple(self) -> tuple[str, str, str, str, str]:
        return (str(self.tenant_id), str(self.client_id), str(self.principal_id),
                self.operation_id, self.idempotency_key)


class Store(Protocol):
    def claim(self, identity: BoundIdentity, request_fingerprint: str): ...
    def get(self, identity: BoundIdentity): ...


class ReplayBoundary:
    """Evidence harness enforcing externally supplied decisions before store use.

    No token introspection, role model, tenant policy, or result-resource mapping
    is implemented here. authorize_result MUST use a trusted external resource
    authorization source and MUST NOT infer permission from an idempotency key.
    The three callbacks run freshly on EVERY claim/read attempt, including
    retry, conflict, tombstone and expired-response paths. A denial or callback
    error never accesses the store or reveals whether an idempotency key exists.

    A synchronous preflight is NOT an atomic authorization snapshot: revoked
    permissions after the preflight may race storage access. A conformant
    service needs its own transaction/consistency and revocation controls.
    """

    def __init__(self, store: Store,
                 authenticate: Callable[[object], VerifiedActor],
                 authorize_operation: Callable[[VerifiedActor, str], bool],
                 authorize_result: Callable[[VerifiedActor, str], bool]):
        if not all(callable(cb) for cb in (
            authenticate, authorize_operation, authorize_result
        )):
            raise ValueError("trusted callbacks required")
        if not callable(getattr(store, "claim", None)) or not callable(getattr(store, "get", None)):
            raise ValueError("store claim/get required")
        self._store = store
        self._authenticate = authenticate
        self._authorize_operation = authorize_operation
        self._authorize_result = authorize_result

    def _check(self, credentials: object, operation_id: str,
               idempotency_key: str) -> BoundIdentity:
        # Evaluate all inputs and callbacks before performing *any* store action.
        if (type(operation_id) is not str or not operation_id or
                operation_id != operation_id.strip() or
                type(idempotency_key) is not str or not idempotency_key or
                idempotency_key != idempotency_key.strip()):
            raise AccessDenied()
        try:
            actor = self._authenticate(credentials)
            if not isinstance(actor, VerifiedActor) or not all(
                type(value) is UUID for value in (
                    actor.tenant_id, actor.client_id, actor.principal_id
                )
            ):
                raise ValueError("unverified actor")
            # Only explicit boolean True constitutes allow (never truthy strings).
            if self._authorize_operation(actor, operation_id) is not True:
                raise ValueError("operation denied")
            if self._authorize_result(actor, operation_id) is not True:
                raise ValueError("result denied")
        except Exception:
            # Do not disclose token validity, membership, authorization reason,
            # stored-record existence, or provider errors to the caller.
            raise AccessDenied() from None
        return BoundIdentity(actor.tenant_id, actor.client_id, actor.principal_id,
                             operation_id, idempotency_key)

    def claim(self, credentials: object, operation_id: str,
              idempotency_key: str, request_fingerprint: str):
        if type(request_fingerprint) is not str or not request_fingerprint:
            raise AccessDenied()
        identity = self._check(credentials, operation_id, idempotency_key)
        return self._store.claim(identity, request_fingerprint)

    def get(self, credentials: object, operation_id: str,
            idempotency_key: str):
        identity = self._check(credentials, operation_id, idempotency_key)
        return self._store.get(identity)

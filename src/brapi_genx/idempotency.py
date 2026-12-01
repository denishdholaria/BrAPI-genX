"""Persistent idempotency state machine for BrAPI-GenX (Slice 5).

Authoritative PostgreSQL-backed store. Shares a single schema with the
TypeScript/Bun implementation; both runtimes read and write the same
``genx_idempotency_records`` table.

This module does NOT redesign the JCS fingerprint pipeline. It consumes
``request_fingerprint_digest`` output (a hex SHA-256 string) and persists it.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Optional

import psycopg
from psycopg import errors as pg_errors


class IdempotencyStatus(str, Enum):
    CLAIMED = "claimed"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    INDETERMINATE = "indeterminate"
    TOMBSTONED = "tombstoned"


TERMINAL_STATUSES = {IdempotencyStatus.COMPLETED, IdempotencyStatus.TERMINAL_FAILURE, IdempotencyStatus.TOMBSTONED}

 
class LeaseOwnershipLostError(RuntimeError):
    """The caller's claim token is no longer the current, unexpired lease."""

    code = "IDEMPOTENCY_LEASE_LOST"

    def __init__(self, transition: str):
        self.transition = transition
        super().__init__(f"{transition}: execution lease is no longer current or valid")


@dataclass(frozen=True)
class IdempotencyIdentity:
    tenant_id: uuid.UUID
    client_id: uuid.UUID
    principal_id: uuid.UUID
    operation_id: str
    idempotency_key: str

    def as_tuple(self):
        return (str(self.tenant_id), str(self.client_id), str(self.principal_id),
                self.operation_id, self.idempotency_key)


@dataclass
class IdempotencyRecord:
    identity: IdempotencyIdentity
    request_fingerprint: str
    canonicalization_profile: str = "jcs-rfc8785:v1"
    fingerprint_algorithm: str = "sha256"
    status: IdempotencyStatus = IdempotencyStatus.IN_PROGRESS
    lease_owner: Optional[str] = None
    lease_token: Optional[uuid.UUID] = None
    lease_expires_at: Optional[datetime] = None
    retry_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    response_http_status: Optional[int] = None
    response_body: Any = None
    response_content_type: Optional[str] = None
    response_headers: Optional[dict] = None
    response_expires_at: Optional[datetime] = None
    tombstone_expires_at: Optional[datetime] = None
    failure_kind: Optional[str] = None
    failure_info: Optional[Any] = None

    @property
    def response_expired(self) -> bool:
        if self.response_expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.response_expires_at

    @property
    def tombstone_expired(self) -> bool:
        if self.tombstone_expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.tombstone_expires_at


COLUMNS = (
    "tenant_id, client_id, principal_id, operation_id, idempotency_key, "
    "request_fingerprint, fingerprint_algorithm, canonicalization_profile, status, "
    "lease_owner, lease_token, lease_expires_at, retry_count, created_at, updated_at, completed_at, "
    "response_http_status, response_body, response_content_type, response_headers, "
    "response_expires_at, tombstone_expires_at, failure_kind, failure_info"
)


def _row_to_record(row: tuple) -> IdempotencyRecord:
    (tenant_id, client_id, principal_id, operation_id, idempotency_key,
     request_fingerprint, fingerprint_algorithm, canonicalization_profile, status,
     lease_owner, lease_token, lease_expires_at, retry_count, created_at, updated_at, completed_at,
     response_http_status, response_body, response_content_type, response_headers,
     response_expires_at, tombstone_expires_at, failure_kind, failure_info) = row
    ident = IdempotencyIdentity(
        tenant_id=uuid.UUID(str(tenant_id)),
        client_id=uuid.UUID(str(client_id)),
        principal_id=uuid.UUID(str(principal_id)),
        operation_id=operation_id,
        idempotency_key=idempotency_key,
    )
    # Never expose expired stored results even before background cleanup.
    response_withheld = (
        status == IdempotencyStatus.TOMBSTONED.value
        or (response_expires_at is not None
            and response_expires_at <= datetime.now(timezone.utc))
    )
    return IdempotencyRecord(
        identity=ident,
        request_fingerprint=request_fingerprint,
        canonicalization_profile=canonicalization_profile,
        fingerprint_algorithm=fingerprint_algorithm,
        status=IdempotencyStatus(status),
        lease_owner=lease_owner,
        lease_token=uuid.UUID(str(lease_token)) if lease_token is not None else None,
        lease_expires_at=lease_expires_at,
        retry_count=retry_count or 0,
        created_at=created_at,
        updated_at=updated_at,
        completed_at=completed_at,
        response_http_status=None if response_withheld else response_http_status,
        response_body=None if response_withheld else response_body,
        response_content_type=None if response_withheld else response_content_type,
        response_headers=None if response_withheld else response_headers,
        response_expires_at=response_expires_at,
        tombstone_expires_at=tombstone_expires_at,
        failure_kind=failure_kind,
        failure_info=failure_info,
    )


class PostgresIdempotencyStore:
    """PostgreSQL-backed authoritative idempotency store."""

    def __init__(
        self,
        dsn: str,
        response_ttl: timedelta = timedelta(days=7),
        tombstone_ttl: timedelta = timedelta(days=30),
        lease_seconds: int = 300,
    ):
        self.dsn = dsn
        self.response_ttl = response_ttl
        self.tombstone_ttl = tombstone_ttl
        self.lease_seconds = lease_seconds
        self._closed = False

    def close(self) -> None:
        """Release any database resources held by this store.

        The store uses short-lived connections, so this primarily marks the
        store as closed for lifecycle/shutdown purposes.
        """
        self._closed = True

    def _connect(self):
        return psycopg.connect(self.dsn)

    def migrate(self) -> None:
        """Apply the shared schema and the idempotent claim-fencing migration."""
        import pathlib

        root = pathlib.Path(__file__).resolve().parents[2] / "migrations"
        for name in ("0001_idempotency_state.sql", "0007_idempotency_claim_fencing.sql"):
            path = root / name
            if not path.is_file():
                raise RuntimeError(f"required idempotency migration missing: {name}")
            sql = path.read_text(encoding="utf-8")
            with self._connect() as conn:
                with conn.cursor() as cur:
                    try:
                        cur.execute(sql)
                    except pg_errors.DuplicateObject:
                        conn.rollback()
                        if name != "0001_idempotency_state.sql":
                            raise
                conn.commit()

    # ---------- claim ----------
    def claim(
        self,
        identity: IdempotencyIdentity,
        request_fingerprint: str,
        canonicalization_profile: str = "jcs-rfc8785:v1",
        lease_owner: Optional[str] = None,
    ):
        """Acquire a new, unique fencing token for this claim epoch.

        Expiry permits takeover. Completion/failure are accepted only while
        this exact token remains current and the database-clock lease is valid.
        A same-owner reacquisition still rotates the token.
        """
        owner = lease_owner or str(uuid.uuid4())
        token = uuid.uuid4()
        now = datetime.now(timezone.utc)
        t = identity.as_tuple()

        insert_sql = (
            f"INSERT INTO genx_idempotency_records ({COLUMNS}) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
            "clock_timestamp()+(%s * interval '1 second'),"
            "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            f"RETURNING {COLUMNS}"
        )
        insert_values = (
            *t, request_fingerprint, "sha256", canonicalization_profile,
            IdempotencyStatus.IN_PROGRESS.value, owner, token, self.lease_seconds,
            0, now, now, None, None, None, None, None, None, None, None, None,
        )

        # 1. Try insert. The database clock defines the lease interval.
        try:
            with self._connect() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(insert_sql, insert_values)
                        row = cur.fetchone()
            return _row_to_record(row), "acquired"
        except pg_errors.UniqueViolation:
            pass

        # 2. Lock the existing identity and make one linearized decision.
        with self._connect() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT {COLUMNS}, "
                        "(lease_expires_at > clock_timestamp()) AS lease_valid, "
                        "COALESCE(tombstone_expires_at <= clock_timestamp(), FALSE) "
                        "AS tombstone_expired_db "
                        "FROM genx_idempotency_records "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s FOR UPDATE",
                        t,
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise RuntimeError("idempotency record vanished")
                    existing = _row_to_record(row[:-2])
                    lease_valid, tombstone_expired_db = row[-2], row[-1]

                    if existing.request_fingerprint != request_fingerprint:
                        return existing, "conflict"

                    if tombstone_expired_db:
                        cur.execute(
                            "DELETE FROM genx_idempotency_records WHERE tenant_id=%s "
                            "AND client_id=%s AND principal_id=%s AND operation_id=%s "
                            "AND idempotency_key=%s",
                            t,
                        )
                        cur.execute(insert_sql, insert_values)
                        return _row_to_record(cur.fetchone()), "acquired"

                    if existing.status in (
                        IdempotencyStatus.COMPLETED, IdempotencyStatus.TOMBSTONED
                    ):
                        return existing, "replay"

                    if lease_valid and existing.lease_owner not in (None, owner):
                        return existing, "in_progress"

                    cur.execute(
                        "UPDATE genx_idempotency_records SET status=%s, lease_owner=%s, "
                        "lease_token=%s, lease_expires_at="
                        "clock_timestamp()+(%s * interval '1 second'), "
                        "updated_at=clock_timestamp(), retry_count=retry_count+1 "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s "
                        f"RETURNING {COLUMNS}",
                        (IdempotencyStatus.IN_PROGRESS.value, owner, token,
                         self.lease_seconds, *t),
                    )
                    updated = cur.fetchone()
                    if updated is None:
                        raise RuntimeError("idempotency claim disappeared during reclaim")
                    return _row_to_record(updated), "acquired"

    # ---------- complete ----------
    def complete(
        self,
        identity: IdempotencyIdentity,
        request_fingerprint: str,
        lease_token: uuid.UUID,
        response_http_status: int,
        response_body: Any = None,
        response_content_type: str = "application/json",
        response_headers: Optional[dict] = None,
        completed_at: Optional[datetime] = None,
    ) -> IdempotencyRecord:
        if not isinstance(lease_token, uuid.UUID):
            raise ValueError("complete requires the UUID lease token returned by claim")
        now = completed_at or datetime.now(timezone.utc)
        resp_expires = now + self.response_ttl
        tomb_expires = now + self.tombstone_ttl
        body_json = response_body
        with self._connect() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE genx_idempotency_records SET "
                        f"status=%s, completed_at=%s, response_http_status=%s, response_body=%s, "
                        f"response_content_type=%s, response_headers=%s, response_expires_at=%s, "
                        f"tombstone_expires_at=%s, lease_owner=NULL, lease_token=NULL, "
                        f"lease_expires_at=NULL, updated_at=clock_timestamp() "
                        f"WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        f"AND operation_id=%s AND idempotency_key=%s "
                        f"AND request_fingerprint=%s AND status='in_progress' "
                        f"AND lease_token=%s AND lease_expires_at>clock_timestamp() "
                        f"RETURNING {COLUMNS}",
                        (IdempotencyStatus.COMPLETED.value, now, response_http_status,
                         psycopg.types.json.Jsonb(body_json) if body_json is not None else None,
                         response_content_type,
                         psycopg.types.json.Jsonb(response_headers) if response_headers is not None else None,
                         resp_expires, tomb_expires, *identity.as_tuple(),
                         request_fingerprint, lease_token),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise LeaseOwnershipLostError("complete")
                    return _row_to_record(row)

    # ---------- fail ----------
    def fail(
        self,
        identity: IdempotencyIdentity,
        request_fingerprint: str,
        lease_token: uuid.UUID,
        retryable: bool = True,
        failure_kind: Optional[str] = None,
        failure_info: Optional[Any] = None,
    ) -> IdempotencyRecord:
        if not isinstance(lease_token, uuid.UUID):
            raise ValueError("fail requires the UUID lease token returned by claim")
        status = IdempotencyStatus.RETRYABLE_FAILURE if retryable else IdempotencyStatus.TERMINAL_FAILURE
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE genx_idempotency_records SET status=%s, failure_kind=%s, "
                        f"failure_info=%s, lease_owner=NULL, lease_token=NULL, "
                        f"lease_expires_at=NULL, updated_at=clock_timestamp() "
                        f"WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        f"AND operation_id=%s AND idempotency_key=%s "
                        f"AND request_fingerprint=%s AND status='in_progress' "
                        f"AND lease_token=%s AND lease_expires_at>clock_timestamp() "
                        f"RETURNING {COLUMNS}",
                        (status.value, failure_kind,
                         psycopg.types.json.Jsonb(failure_info) if failure_info is not None else None,
                         *identity.as_tuple(), request_fingerprint, lease_token),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise LeaseOwnershipLostError("fail")
                    return _row_to_record(row)

    # ---------- get ----------
    def get(self, identity: IdempotencyIdentity) -> Optional[IdempotencyRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT {COLUMNS} FROM genx_idempotency_records "
                    f"WHERE tenant_id=%s AND client_id=%s AND principal_id=%s AND operation_id=%s AND idempotency_key=%s",
                    (str(identity.tenant_id), str(identity.client_id), str(identity.principal_id),
                     identity.operation_id, identity.idempotency_key),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return _row_to_record(row)

    # ---------- cleanup ----------
    def cleanup_expired(self) -> int:
        """Scrub expired responses first, while preserving live tombstones.

        Return count of permanently deleted identities, not scrub transitions.
        """
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE genx_idempotency_records SET status=%s, "
                        "response_http_status=NULL, response_body=NULL, "
                        "response_content_type=NULL, response_headers=NULL, "
                        "updated_at=%s WHERE status=%s "
                        "AND response_expires_at IS NOT NULL "
                        "AND response_expires_at <= %s "
                        "AND (tombstone_expires_at IS NULL OR tombstone_expires_at > %s)",
                        (IdempotencyStatus.TOMBSTONED.value, now,
                         IdempotencyStatus.COMPLETED.value, now, now),
                    )
                    cur.execute(
                        "DELETE FROM genx_idempotency_records "
                        "WHERE tombstone_expires_at IS NOT NULL "
                        "AND tombstone_expires_at < %s",
                        (now,),
                    )
                    deleted = cur.rowcount
            conn.commit()
        return deleted

    # ---------- purge all (testing) ----------
    def purge(self) -> None:
        with self._connect() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM genx_idempotency_records")
            conn.commit()


__all__ = [
    "IdempotencyStatus",
    "IdempotencyIdentity",
    "IdempotencyRecord",
    "PostgresIdempotencyStore",
    "LeaseOwnershipLostError",
    "TERMINAL_STATUSES",
]

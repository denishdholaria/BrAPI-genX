"""Mission 213: illustrative atomic business mutation and transactional outbox.

This is a REFERENCE EXPERIMENT against an isolated PostgreSQL database.
It is not an external-effect sender, authenticated service, or certification.
The existing idempotency store still has a separate raw complete() method;
production callers must enforce a single authoritative write path.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


class CoordinationRejected(RuntimeError):
    """Internal write-path rejection; no public response policy is implied."""


class InjectedRollback(RuntimeError):
    """Synthetic fault raised before the database commits."""


@dataclass(frozen=True)
class CommittedEffect:
    effect_id: UUID
    event_id: UUID


@dataclass(frozen=True)
class LeasedEvent:
    event_id: UUID
    effect_id: UUID
    payload: Any
    lease_token: UUID
    attempts: int


class ReferenceOutboxCoordinator:
    """Demonstrate an all-or-nothing effect+outbox+idempotency transition.

    The consumer of this reference MUST already have authenticated and
    authorized the operation; this object neither authenticates nor authorizes.
    The caller must obtain an execution lease through the existing store and
    pass the current owner. Direct use of the raw store can bypass this model.
    """

    def __init__(self, store: Any):
        if not isinstance(getattr(store, "dsn", None), str) or not store.dsn:
            raise ValueError("PostgreSQL-backed store required")
        # Never allow this experimental business/outbox adapter to run against
        # an arbitrary DSN, even if it was accidentally imported by a service.
        if (os.environ.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
                or os.environ.get("GENX_IDEMPOTENCY_DSN") != store.dsn):
            raise ValueError("reference outbox requires an explicitly isolated test database")
        self.store = store
        if (store.response_ttl <= timedelta(0)
                or store.tombstone_ttl <= store.response_ttl):
            raise ValueError("reference retention requires tombstone after response")

    def create_reference_tables(self) -> None:
        """Explicit setup, ONLY for a disposable reference database."""
        sql = (Path(__file__).resolve().parents[2] /
               "migrations/0002_reference_transactional_outbox.sql").read_text()
        with psycopg.connect(self.store.dsn) as conn:
            conn.execute(sql)

    def commit_claimed_effect(
        self, identity: Any, fingerprint: str, lease_owner: str, lease_token: UUID,
        business_value: Any, event_payload: Any, *, fault: str | None = None
    ) -> CommittedEffect:
        """Commit business fact, outbox event, and replay outcome in ONE transaction.

        Faults after either insert force rollback, not partial publication.
        A worker with an expired or superseded lease cannot commit.
        No network transmission occurs inside the database transaction.
        """
        if fault not in (None, "after_business", "after_outbox"):
            raise ValueError("unsupported test fault")
        if (not isinstance(fingerprint, str) or not fingerprint
                or not isinstance(lease_owner, str) or not lease_owner
                or not isinstance(lease_token, UUID)):
            raise CoordinationRejected("missing claim credentials")
        effect_id, event_id = uuid4(), uuid4()
        with psycopg.connect(self.store.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT request_fingerprint, status, lease_owner, lease_token, "
                        "(lease_expires_at > clock_timestamp()) AS lease_valid "
                        "FROM genx_idempotency_records "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s FOR UPDATE",
                        identity.as_tuple(),
                    )
                    row = cur.fetchone()
                    if (row is None or row[0] != fingerprint or row[1] != "in_progress"
                            or row[2] != lease_owner or row[3] != lease_token
                            or row[4] is not True):
                        raise CoordinationRejected("missing, mismatched or stale execution lease")
                    cur.execute(
                        "INSERT INTO genx_reference_business_effects "
                        "(effect_id, tenant_id, client_id, principal_id, operation_id, "
                        "idempotency_key, fingerprint, business_value) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (effect_id, *identity.as_tuple(), fingerprint, Jsonb(business_value)),
                    )
                    if fault == "after_business":
                        raise InjectedRollback("business write without commit")
                    cur.execute(
                        "INSERT INTO genx_reference_outbox "
                        "(event_id, effect_id, payload) VALUES (%s,%s,%s)",
                        (event_id, effect_id, Jsonb(event_payload)),
                    )
                    if fault == "after_outbox":
                        raise InjectedRollback("outbox write without commit")

                    # Do not call store.complete(): it uses a second connection
                    # and cannot participate in this database transaction.
                    now = datetime.now(timezone.utc)
                    cur.execute(
                        "UPDATE genx_idempotency_records SET status='completed', "
                        "completed_at=%s, response_http_status=202, "
                        "response_body=%s, response_content_type='application/json', "
                        "response_headers=NULL, response_expires_at=%s, "
                        "tombstone_expires_at=%s, lease_owner=NULL, lease_token=NULL, "
                        "lease_expires_at=NULL, updated_at=clock_timestamp() "
                        "WHERE tenant_id=%s AND client_id=%s AND principal_id=%s "
                        "AND operation_id=%s AND idempotency_key=%s "
                        "AND status='in_progress' AND request_fingerprint=%s "
                        "AND lease_owner=%s AND lease_token=%s "
                        "AND lease_expires_at>clock_timestamp()",
                        (now, Jsonb({"effectId": str(effect_id), "eventId": str(event_id)}),
                         now + self.store.response_ttl,
                         now + self.store.tombstone_ttl,
                         *identity.as_tuple(), fingerprint, lease_owner, lease_token),
                    )
                    if cur.rowcount != 1:
                        raise CoordinationRejected("lost execution lease before completion")
        return CommittedEffect(effect_id, event_id)

    def lease_next(self, worker: str, *, lease_seconds: int = 30) -> LeasedEvent | None:
        """SKIP LOCKED dispatch claim. Intended for one authorized worker process.

        An expired lease is redeliverable. Senders MUST use stable event_id as
        downstream deduplication key or perform independent reconciliation.
        """
        if not isinstance(worker, str) or not worker or not 1 <= lease_seconds <= 3600:
            raise ValueError("invalid dispatch lease")
        token = uuid4()
        with psycopg.connect(self.store.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "WITH eligible AS ("
                        " SELECT event_id FROM genx_reference_outbox "
                        " WHERE state='pending' OR (state='leased' "
                        " AND lease_expires_at <= clock_timestamp()) "
                        " ORDER BY created_at, event_id LIMIT 1 FOR UPDATE SKIP LOCKED"
                        ") "
                        "UPDATE genx_reference_outbox o SET state='leased', "
                        "lease_owner=%s, lease_token=%s, "
                        "lease_expires_at=clock_timestamp()+(%s * interval '1 second'), "
                        "attempts=attempts+1 "
                        "FROM eligible e WHERE o.event_id=e.event_id "
                        "RETURNING o.event_id, o.effect_id, o.payload, o.attempts",
                        (worker, token, lease_seconds),
                    )
                    row = cur.fetchone()
        if row is None:
            return None
        return LeasedEvent(row[0], row[1], row[2], token, row[3])

    def acknowledge(self, event_id: UUID, token: UUID) -> bool:
        """Fence stale workers; acknowledge ONLY the current unexpired lease."""
        with psycopg.connect(self.store.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE genx_reference_outbox SET state='delivered', "
                        "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, "
                        "delivered_at=clock_timestamp() "
                        "WHERE event_id=%s AND lease_token=%s AND state='leased' "
                        "AND lease_expires_at>clock_timestamp()",
                        (event_id, token),
                    )
                    return cur.rowcount == 1

    def release(self, event_id: UUID, token: UUID) -> bool:
        """Explicitly retry a failed send; a lost lease cannot be released."""
        with psycopg.connect(self.store.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE genx_reference_outbox SET state='pending', "
                        "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL "
                        "WHERE event_id=%s AND lease_token=%s AND state='leased' "
                        "AND lease_expires_at>clock_timestamp()",
                        (event_id, token),
                    )
                    return cur.rowcount == 1

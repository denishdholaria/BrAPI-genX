"""Mission 216: test-only bounded outbox recovery and operator review.

This module implements an optional alternative to Mission 213's raw dispatcher.
The original raw outbox APIs remain directly callable: this is NOT a mandatory
service integration or an approved D-22 authorization/identity contract.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from uuid import UUID, uuid4

import psycopg

from .reference_outbox import (
    CoordinationRejected, LeasedEvent, ReferenceOutboxCoordinator,
)


ALLOWED_FAILURES = frozenset((
    "receiver_unavailable", "ambiguous_delivery",
    "permanent_rejection", "inconsistent_receipt",
))
PERMANENT_FAILURES = frozenset(("permanent_rejection", "inconsistent_receipt"))
ALLOWED_RECEIPTS = frozenset(("applied", "missing", "unknown", "inconsistent"))


@dataclass(frozen=True)
class AttemptOutcome:
    event_id: UUID
    state: str
    attempt: int


class ReferenceRecovery:
    """Fenced dispatch with limited attempts and explicit quarantine.

    The caller must already possess an authorized worker context. This object
    accepts no production credentials and has no service-level identity check.
    All database changes are confined to the disposable sender test database.
    """

    def __init__(
        self, coordinator: ReferenceOutboxCoordinator,
        *, max_attempts: int = 3, base_delay_seconds: int = 2,
    ):
        if type(max_attempts) is not int or not 1 <= max_attempts <= 10:
            raise ValueError("reference max_attempts must be between 1 and 10")
        if type(base_delay_seconds) is not int or not 1 <= base_delay_seconds <= 60:
            raise ValueError("reference base delay must be between 1 and 60")
        # This coordinator enforces exact sender DSN + explicit disposable opt-in.
        if not isinstance(coordinator, ReferenceOutboxCoordinator):
            raise TypeError("reference sender coordinator required")
        self.coordinator = coordinator
        self.dsn = coordinator.store.dsn
        self.max_attempts = max_attempts
        self.base_delay_seconds = base_delay_seconds

    def migrate(self) -> None:
        """Apply reference recovery DDL; sender tables must already exist."""
        sql = (Path(__file__).resolve().parents[2] /
               "migrations/0004_reference_outbox_recovery.sql").read_text()
        with psycopg.connect(self.dsn) as conn:
            conn.execute(sql)

    def lease_next(self, worker: str, *, lease_seconds: int = 30) -> LeasedEvent | None:
        if not isinstance(worker, str) or not worker or type(lease_seconds) is not int:
            raise ValueError("invalid reference worker")
        if not 1 <= lease_seconds <= 3600:
            raise ValueError("invalid reference lease duration")
        token = uuid4()
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    # An expired in-flight final attempt is an *unknown*
                    # outcome, not permission to execute attempt max+1.
                    cur.execute(
                        "WITH exhausted AS ("
                        " SELECT event_id FROM genx_reference_outbox"
                        " WHERE attempts >= %s AND ("
                        " (state='leased' AND lease_expires_at <= clock_timestamp())"
                        " OR (state='retry_wait' AND retry_after <= clock_timestamp())"
                        " OR state='pending')"
                        " FOR UPDATE SKIP LOCKED"
                        ") UPDATE genx_reference_outbox o"
                        " SET state='dead_letter',"
                        " quarantined_at=clock_timestamp(),"
                        " last_failure_code='attempts_exhausted',"
                        " lease_owner=NULL, lease_token=NULL,"
                        " lease_expires_at=NULL, retry_after=NULL"
                        " FROM exhausted e WHERE o.event_id=e.event_id",
                        (self.max_attempts,),
                    )
                    cur.execute(
                        "WITH eligible AS ("
                        " SELECT event_id FROM genx_reference_outbox"
                        " WHERE attempts < %s AND ("
                        " state='pending' OR"
                        " (state='retry_wait' AND retry_after <= clock_timestamp()) OR"
                        " (state='leased' AND lease_expires_at <= clock_timestamp()))"
                        " ORDER BY created_at, event_id"
                        " LIMIT 1 FOR UPDATE SKIP LOCKED"
                        ") UPDATE genx_reference_outbox o"
                        " SET state='leased', lease_owner=%s, lease_token=%s,"
                        " lease_expires_at=clock_timestamp()+(%s * interval '1 second'),"
                        " retry_after=NULL, attempts=attempts+1"
                        " FROM eligible e WHERE o.event_id=e.event_id"
                        " RETURNING o.event_id, o.effect_id, o.payload, o.attempts",
                        (self.max_attempts, worker, token, lease_seconds),
                    )
                    row = cur.fetchone()
        if row is None:
            return None
        return LeasedEvent(row[0], row[1], row[2], token, row[3])

    def record_failure(self, event_id: UUID, lease_token: UUID, code: str) -> str:
        """Atomic, token-fenced retry/quarantine; no exception text persisted."""
        if code not in ALLOWED_FAILURES:
            raise ValueError("unapproved reference failure category")
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT attempts FROM genx_reference_outbox"
                        " WHERE event_id=%s AND lease_token=%s AND state='leased'"
                        " AND lease_expires_at > clock_timestamp() FOR UPDATE",
                        (event_id, lease_token),
                    )
                    row = cur.fetchone()
                    if row is None:
                        return "stale"
                    attempts = row[0]
                    if code in PERMANENT_FAILURES or attempts >= self.max_attempts:
                        cur.execute(
                            "UPDATE genx_reference_outbox"
                            " SET state='dead_letter',"
                            " quarantined_at=clock_timestamp(),"
                            " retry_after=NULL, last_failure_code=%s,"
                            " lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL"
                            " WHERE event_id=%s",
                            (code, event_id),
                        )
                        return "dead_letter"
                    seconds = min(60, self.base_delay_seconds * (2 ** (attempts - 1)))
                    cur.execute(
                        "UPDATE genx_reference_outbox"
                        " SET state='retry_wait',"
                        " retry_after=clock_timestamp()+(%s * interval '1 second'),"
                        " quarantined_at=NULL, last_failure_code=%s,"
                        " lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL"
                        " WHERE event_id=%s",
                        (seconds, code, event_id),
                    )
                    return "retry_wait"

    def dispatch_once(
        self, worker: str, send: Callable[[LeasedEvent], str],
    ) -> AttemptOutcome | None:
        """Run one lease and classify the caller-supplied test transport outcome.

        This is not a scheduled worker, receiver authentication, or evidence
        that arbitrary network callbacks are trustworthy. The callback must
        synchronously report one of the fixed synthetic outcome strings.
        """
        lease = self.lease_next(worker)
        if lease is None:
            return None
        try:
            result = send(lease)
        except (OSError, TimeoutError):
            result = "ambiguous_delivery"
        if result in ("applied", "duplicate"):
            state = ("delivered" if self.coordinator.acknowledge(
                lease.event_id, lease.lease_token) else "stale")
        elif result in ("receiver_unavailable", "ambiguous_delivery",
                        "permanent_rejection", "inconsistent_receipt"):
            state = self.record_failure(lease.event_id, lease.lease_token, result)
        else:
            # Unknown callback behavior cannot be silently marked delivered.
            state = self.record_failure(
                lease.event_id, lease.lease_token, "ambiguous_delivery")
        return AttemptOutcome(lease.event_id, state, lease.attempts)

    def operator_review(
        self,
        event_id: UUID,
        operator_id: UUID,
        *,
        authorize: Callable[[UUID, UUID], bool],
        observe_receipt: Callable[[UUID], str],
    ) -> str:
        """Synthetic manual review; only fresh explicit approval permits a read.

        A real service MUST bind these callbacks to independent trusted
        identity and receiver policies, after D-22 decisions. Even an 'applied'
        receipt only allows REQUEUE for a deduplicated delivery/ack attempt:
        it must not mark the outbox delivered without a fresh acknowledgment.
        """
        if not isinstance(event_id, UUID) or not isinstance(operator_id, UUID):
            raise ValueError("operator and event identity must be UUIDs")
        try:
            approved = authorize(operator_id, event_id)
        except Exception:
            approved = False
        if approved is not True:
            raise CoordinationRejected("reference operator review not authorized")
        try:
            observation = observe_receipt(event_id)
        except Exception:
            observation = "unknown"
        if observation not in ALLOWED_RECEIPTS:
            observation = "unknown"

        with psycopg.connect(self.dsn) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT state FROM genx_reference_outbox"
                        " WHERE event_id=%s FOR UPDATE",
                        (event_id,),
                    )
                    row = cur.fetchone()
                    if row is None or row[0] != "dead_letter":
                        raise CoordinationRejected("event not quarantined")
                    decision = ("requeued" if observation in ("applied", "missing")
                                else "held")
                    if decision == "requeued":
                        cur.execute(
                            "UPDATE genx_reference_outbox"
                            " SET state='pending', attempts=0,"
                            " retry_after=NULL, quarantined_at=NULL,"
                            " last_failure_code=NULL,"
                            " lease_owner=NULL, lease_token=NULL,"
                            " lease_expires_at=NULL WHERE event_id=%s",
                            (event_id,),
                        )
                    cur.execute(
                        "INSERT INTO genx_reference_recovery_reviews"
                        " (review_id, event_id, operator_id, receipt_state,"
                        " decision, reason_code)"
                        " VALUES (%s,%s,%s,%s,%s,%s)",
                        (uuid4(), event_id, operator_id, observation, decision,
                         "operator_review" if decision == "requeued" else
                         ("inconsistent_receipt" if observation == "inconsistent"
                          else "receiver_unavailable")),
                    )
                    return decision

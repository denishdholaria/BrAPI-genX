#!/usr/bin/env python3
"""Mission 214–215: independent-process, PostgreSQL-backed reference receiver.

Standalone implementation: deliberately never imports the sender, its
idempotency store, or outbox coordinator. No network endpoint, access control,
or production delivery claim. Run only with an explicitly isolated test DSN.

Usage:
    python Scripts/reference_receiver.py deliver --source-id ... --event-id ... --payload '{"x":1}'
    python Scripts/reference_receiver.py receipt --source-id ... --event-id ...
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb


class InvalidDelivery(Exception):
    pass


class DeliveryConflict(Exception):
    pass


class InconsistentReceipt(Exception):
    pass


class InjectedFailure(Exception):
    pass


def isolated_dsn(env: dict[str, str]) -> str:
    """Require a distinctly addressed, isolated RECEIVER PostgreSQL service.

    The sender data source is never used as a fallback. These guards are for
    a disposable reference harness, not a production data-source validator.
    """
    from urllib.parse import urlsplit

    dsn = env.get("GENX_RECEIVER_DSN", "")
    sender_dsn = env.get("GENX_IDEMPOTENCY_DSN", "")
    if (env.get("GENX_RECEIVER_TEST_DATABASE_ISOLATED") != "1"
            or env.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1"
            or not isinstance(dsn, str) or not isinstance(sender_dsn, str)
            or not dsn.startswith(("postgresql://", "postgres://"))
            or not sender_dsn.startswith(("postgresql://", "postgres://"))):
        raise InvalidDelivery("two isolated PostgreSQL test connections required")
    try:
        recv = urlsplit(dsn)
        send = urlsplit(sender_dsn)
        if (not recv.hostname or not send.hostname or not recv.path.strip("/")
                or recv.port is None or send.port is None
                or (recv.hostname, recv.port) == (send.hostname, send.port)
                or dsn == sender_dsn):
            raise InvalidDelivery("receiver must be a separate PostgreSQL service")
    except ValueError:
        raise InvalidDelivery("invalid disposable database addresses") from None
    return dsn


def parse_delivery(source_id: str, event_id: str, payload: str | None,
                   action: str) -> tuple[str, UUID, dict | None]:
    if not isinstance(source_id, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", source_id):
        raise InvalidDelivery("invalid source identity")
    try:
        parsed_event = UUID(event_id)
    except (ValueError, TypeError, AttributeError):
        raise InvalidDelivery("invalid event identity") from None
    if action == "receipt":
        if payload is not None:
            raise InvalidDelivery("receipt must not carry an event payload")
        return source_id, parsed_event, None
    if payload is None or len(payload.encode("utf-8")) > 65536:
        raise InvalidDelivery("missing or oversized payload")

    def no_duplicate_keys(pairs):
        item = {}
        for key, value in pairs:
            if key in item:
                raise InvalidDelivery("duplicate JSON property")
            item[key] = value
        return item

    def no_nonfinite(value):
        raise InvalidDelivery("nonfinite JSON number")

    try:
        data = json.loads(payload, object_pairs_hook=no_duplicate_keys,
                          parse_constant=no_nonfinite)
    except (ValueError, UnicodeError) as exc:
        raise InvalidDelivery("invalid JSON") from exc
    if not isinstance(data, dict):
        raise InvalidDelivery("event payload must be a JSON object")
    return source_id, parsed_event, data


def deliver(dsn: str, source_id: str, event_id: UUID,
            payload: dict, *, fault: str | None = None) -> str:
    """A new inbox claim and its illustrative effect share ONE transaction.

    The source-id/event-id composite is the receiver's only deduplication
    namespace. Concurrent separate processes race on its PostgreSQL primary
    key: exactly one can commit the effect. A later identical request is
    a duplicate; a changed payload never silently borrows an old receipt.
    """
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO genx_reference_receiver_inbox "
                    "(source_id, event_id, payload) VALUES (%s, %s, %s) "
                    "ON CONFLICT DO NOTHING RETURNING event_id",
                    (source_id, event_id, Jsonb(payload)),
                )
                inserted = cur.fetchone() is not None
                if inserted:
                    if fault == "after_inbox":
                        raise InjectedFailure("inbox inserted but transaction not committed")
                    cur.execute(
                        "INSERT INTO genx_reference_receiver_effects "
                        "(source_id, event_id, applied_payload) VALUES (%s, %s, %s)",
                        (source_id, event_id, Jsonb(payload)),
                    )
                    return "applied"
                cur.execute(
                    "SELECT i.payload, e.applied_payload "
                    "FROM genx_reference_receiver_inbox i "
                    "LEFT JOIN genx_reference_receiver_effects e "
                    "ON i.source_id=e.source_id AND i.event_id=e.event_id "
                    "WHERE i.source_id=%s AND i.event_id=%s FOR UPDATE OF i",
                    (source_id, event_id),
                )
                existing = cur.fetchone()
                if existing is None or existing[1] is None or existing[0] != existing[1]:
                    raise InconsistentReceipt("receiver ledger/effect discrepancy")
                if existing[0] != payload:
                    raise DeliveryConflict("same source/event with different payload")
                return "duplicate"


def receipt(dsn: str, source_id: str, event_id: UUID) -> str:
    """Internal reconciliation-only read. No payload is returned or published."""
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT i.payload, e.applied_payload "
                "FROM genx_reference_receiver_inbox i "
                "LEFT JOIN genx_reference_receiver_effects e "
                "ON i.source_id=e.source_id AND i.event_id=e.event_id "
                "WHERE i.source_id=%s AND i.event_id=%s",
                (source_id, event_id),
            )
            found = cur.fetchone()
    if found is None:
        return "missing"
    if found[1] is None or found[0] != found[1]:
        return "inconsistent"
    return "applied"


def receipt_evidence(dsn: str, source_id: str, event_id: UUID) -> dict:
    """Test-only receiver receipt with content binding, never raw payload.

    SHA-256 is an unkeyed local comparison digest, NOT a signed receipt
    or adopted GenX canonical JSON profile. Authentication remains deferred.
    """
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT i.payload, e.applied_payload "
                "FROM genx_reference_receiver_inbox i "
                "LEFT JOIN genx_reference_receiver_effects e "
                "ON i.source_id=e.source_id AND i.event_id=e.event_id "
                "WHERE i.source_id=%s AND i.event_id=%s",
                (source_id, event_id),
            )
            record = cur.fetchone()
    if record is None:
        state, digest = "missing", None
    elif record[1] is None or record[0] != record[1]:
        state, digest = "inconsistent", None
    else:
        state = "applied"
        payload_bytes = json.dumps(
            record[0], sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        digest = hashlib.sha256(payload_bytes).hexdigest()
    return {
        "source_id": source_id,
        "event_id": str(event_id),
        "state": state,
        "payload_digest": digest,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Mission 214 disposable receiver")
    p.add_argument("action", choices=("deliver", "receipt"))
    p.add_argument("--source-id", required=True)
    p.add_argument("--event-id", required=True)
    p.add_argument("--payload")
    p.add_argument("--fault", choices=("after_inbox", "after_commit_before_reply"))
    args = p.parse_args(argv)

    try:
        dsn = isolated_dsn(os.environ)
        source_id, event_id, payload = parse_delivery(
            args.source_id, args.event_id, args.payload, args.action)
        if args.action == "receipt":
            if args.fault is not None:
                raise InvalidDelivery("fault is not valid for a receipt query")
            state = receipt(dsn, source_id, event_id)
            if state == "inconsistent":
                raise InconsistentReceipt("receiver ledger/effect discrepancy")
        else:
            state = deliver(dsn, source_id, event_id, payload,
                            fault=args.fault)
            if args.fault == "after_commit_before_reply" and state == "applied":
                # Commit is complete. Abrupt process death means the caller
                # received no acknowledgment and MUST treat delivery as unknown.
                os._exit(86)
        print(json.dumps({"state": state}, separators=(",", ":")), flush=True)
        return 0
    except InvalidDelivery:
        print("invalid disposable receiver request", file=sys.stderr)
        return 2
    except DeliveryConflict:
        print("conflicting event delivery", file=sys.stderr)
        return 3
    except InconsistentReceipt:
        print("inconsistent receiver receipt; reconciliation required", file=sys.stderr)
        return 4
    except InjectedFailure:
        print("simulated pre-commit receiver crash", file=sys.stderr)
        return 85
    except psycopg.Error:
        # Do not disclose connection strings, database rows or credentials.
        print("receiver storage failed", file=sys.stderr)
        return 5


if __name__ == "__main__":
    sys.exit(main())

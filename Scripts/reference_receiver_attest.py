#!/usr/bin/env python3
"""Standalone, disposable receiver receipt signer for Mission 218 tests ONLY.

Does not import sender-side implementation. A shared test key is not a real
receiver authentication credential and this is not a GenX endpoint.
"""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import time
from uuid import UUID, uuid4

from reference_receiver import isolated_dsn, receipt_evidence, InvalidDelivery


def main(argv=None):
    p = argparse.ArgumentParser(description="Disposable signed receipt experiment")
    p.add_argument("--source-id", required=True)
    p.add_argument("--receiver-id", required=True)
    p.add_argument("--event-id", required=True)
    p.add_argument("--challenge", required=True)
    p.add_argument("--key-id", help="opt-in Mission 219 keyed receipt epoch")
    args = p.parse_args(argv)
    try:
        dsn = isolated_dsn(os.environ)
        if (not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", args.source_id)
                or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", args.receiver_id)
                or not re.fullmatch(r"[0-9a-f]{32}", args.challenge)):
            raise ValueError("invalid reference scope or challenge")
        event_id = UUID(args.event_id)
        if str(event_id) != args.event_id:
            raise ValueError("noncanonical event id")
        key_hex = os.environ.get("GENX_REFERENCE_RECEIPT_KEY_HEX", "")
        if not re.fullmatch(r"[0-9a-f]{64,}", key_hex) or len(key_hex) % 2:
            raise ValueError("missing disposable key")
        key = bytes.fromhex(key_hex)
        claim = receipt_evidence(dsn, args.source_id, event_id)
        claim.update({
            "receiver_id": args.receiver_id,
            "receipt_id": str(uuid4()),
            "challenge": args.challenge,
            "issued_at": int(time.time()),
        })
        if args.key_id is not None:
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", args.key_id):
                raise ValueError("invalid test key id")
            claim["key_id"] = args.key_id
        domain = (b"genx-disposable-receipt-rotating-v1\n"
                  if args.key_id is not None else b"genx-disposable-receipt-v1\n")
        mac = hmac.new(
            key, domain +
            json.dumps(claim, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        print(json.dumps({**claim, "mac": mac}, sort_keys=True,
                         separators=(",", ":")))
        return 0
    except (InvalidDelivery, ValueError, OSError):
        print("invalid disposable attestation request", file=sys.stderr)
        return 2
    except Exception:
        # In the test-only signer, never print database errors or credentials.
        print("disposable receipt unavailable", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())

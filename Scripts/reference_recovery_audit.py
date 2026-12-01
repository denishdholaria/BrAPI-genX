#!/usr/bin/env python3
"""Mission 217: read-only, single-event reference recovery-audit exporter.

Run ONLY against the disposable reference sender PostgreSQL. A local SHA-256
checksum is not a signature, immutable audit log, or production evidence.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from brapi_genx.reference_receipt_evidence import audit_snapshot, verify_snapshot


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reference-only recovery audit")
    parser.add_argument("--event-id", required=True)
    parser.add_argument("--expected-sha256")
    args = parser.parse_args(argv)
    try:
        event_id = UUID(args.event_id)
    except ValueError:
        print("invalid reference event identifier", file=sys.stderr)
        return 2
    if args.expected_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", args.expected_sha256):
        print("invalid expected checksum", file=sys.stderr)
        return 2
    try:
        bundle = audit_snapshot(
            os.environ.get("GENX_IDEMPOTENCY_DSN", ""), event_id)
        if not verify_snapshot(bundle):
            print("reference audit validation failed", file=sys.stderr)
            return 4
        if (args.expected_sha256 is not None and
                not hmac.compare_digest(args.expected_sha256, bundle["sha256"])):
            print("reference audit checksum mismatch", file=sys.stderr)
            return 4
    except (ValueError, LookupError, OSError):
        print("isolated reference audit is unavailable", file=sys.stderr)
        return 2
    print(json.dumps(bundle, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())

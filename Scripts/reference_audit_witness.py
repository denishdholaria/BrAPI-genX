#!/usr/bin/env python3
"""Mission 218: offline, separately keyed reference audit checkpoint experiment.

A witness MUST be retained outside sender storage with its independent key.
Not a trusted timestamp, third-party signature or immutable audit ledger.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from brapi_genx.reference_provenance import make_witness, verify_witness


def main(argv=None):
    p = argparse.ArgumentParser(description="Offline disposable audit witness")
    p.add_argument("action", choices=("seal", "verify"))
    p.add_argument("--audit", required=True, help="exported reference audit JSON file")
    p.add_argument("--witness", help="separately retained witness JSON for verify")
    args = p.parse_args(argv)
    try:
        key_hex = os.environ.get("GENX_REFERENCE_AUDIT_WITNESS_KEY_HEX", "")
        if (not re.fullmatch(r"[0-9a-f]{64,}", key_hex)
                or len(key_hex) % 2):
            raise ValueError("missing independent witness key")
        key = bytes.fromhex(key_hex)
        if args.action == "verify" and not args.witness:
            raise ValueError("missing offline witness")

        def no_duplicate_keys(pairs):
            out = {}
            for k, v in pairs:
                if k in out:
                    raise ValueError("duplicate audit JSON property")
                out[k] = v
            return out

        def load(path):
            # A reference diagnostic, not a trusted arbitrary filesystem reader.
            if Path(path).stat().st_size > 1000000:
                raise ValueError("oversized reference audit")
            return json.loads(Path(path).read_text(encoding="utf-8"),
                              object_pairs_hook=no_duplicate_keys)

        bundle = load(args.audit)
        if args.action == "seal":
            witness = make_witness(bundle, key)
            print(json.dumps(witness, sort_keys=True, separators=(",", ":")))
            return 0
        witness = load(args.witness)
        if not verify_witness(bundle, witness, key):
            print("offline witness mismatch", file=sys.stderr)
            return 4
        print("offline reference witness verified")
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print("invalid or unavailable reference witness input", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

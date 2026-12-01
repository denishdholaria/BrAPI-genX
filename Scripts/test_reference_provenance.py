#!/usr/bin/env python3
"""Offline negative controls for Mission 218 synthetic receipt provenance."""
from __future__ import annotations
import copy
import secrets
import sys
import time
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from brapi_genx.reference_provenance import sign_claim, verify_claim

KEY = b"reference-test-key-do-not-use-in-production-xxxxxxxx"
EVENT = uuid4()
SOURCE = "m218-sender"
RECEIVER = "m218-receiver"
CHALLENGE = "ab" * 16
NOW = int(time.time())


def fields():
    return {
        "source_id": SOURCE, "receiver_id": RECEIVER,
        "event_id": str(EVENT), "receipt_id": str(uuid4()),
        "challenge": CHALLENGE, "state": "applied",
        "payload_digest": "a" * 64, "issued_at": NOW,
    }


def status(claim, **kwargs):
    return verify_claim(
        claim, key=KEY, source_id=kwargs.get("source_id", SOURCE),
        receiver_id=kwargs.get("receiver_id", RECEIVER),
        event_id=kwargs.get("event_id", EVENT),
        challenge=kwargs.get("challenge", CHALLENGE),
        now=kwargs.get("now", NOW),
    ).status


class ReceiptProvenanceTests(unittest.TestCase):
    def test_good_receipt_only_proves_test_key_possession(self):
        self.assertEqual(status(sign_claim(fields(), KEY)), "verified")

    def test_bad_or_omitted_mac_is_unverifiable(self):
        original = sign_claim(fields(), KEY)
        for variant in ("f" * 64, "", None):
            changed = dict(original, mac=variant)
            self.assertEqual(status(changed), "unverifiable")
        changed = dict(original)
        changed["state"] = "missing"
        self.assertEqual(status(changed), "unverifiable")
        changed = dict(original)
        changed["extra"] = True
        self.assertEqual(status(changed), "unverifiable")

    def test_independent_scope_and_receiver_binding(self):
        signed = sign_claim(fields(), KEY)
        self.assertEqual(status(signed, source_id="different"), "scope_conflict")
        self.assertEqual(status(signed, receiver_id="different"), "scope_conflict")
        self.assertEqual(status(signed, event_id=uuid4()), "scope_conflict")

    def test_nonce_and_freshness_windows(self):
        signed = sign_claim(fields(), KEY)
        self.assertEqual(status(signed, challenge="cd" * 16),
                         "challenge_mismatch")
        self.assertEqual(status(signed, now=NOW + 121), "expired")
        self.assertEqual(status(signed, now=NOW - 11), "future")
        self.assertEqual(status(signed, now=NOW + 120), "verified")
        self.assertEqual(status(signed, now=NOW - 10), "verified")

    def test_strict_types_and_weak_key_fail_closed(self):
        for change in (
            {"issued_at": True}, {"receipt_id": "not-uuid"},
            {"challenge": "random"}, {"payload_digest": "BAD"},
            {"state": "delivered"}, {"event_id": 3},
        ):
            self.assertEqual(status(sign_claim(dict(fields(), **change), KEY)),
                             "unverifiable")
        with self.assertRaises(ValueError):
            sign_claim(fields(), b"short")
        with self.assertRaises(ValueError):
            verify_claim(sign_claim(fields(), KEY), key=b"short",
                         source_id=SOURCE, receiver_id=RECEIVER,
                         event_id=EVENT, challenge=CHALLENGE, now=NOW)


if __name__ == "__main__":
    unittest.main(verbosity=2)

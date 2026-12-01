#!/usr/bin/env python3
"""Mission 219: offline negative controls for synthetic key/clock boundaries.

No production identity, key-management system or independent clock exists.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from brapi_genx.reference_trust_boundary import (
    KeyEpoch, KeyRing, clock_consistent, enforce_key_separation,
    sign_versioned_receipt, verify_versioned_receipt,
)

NOW = 1800000000
EVENT = uuid4()
FIELDS = {
    "source_id": "test-source", "receiver_id": "test-receiver",
    "event_id": str(EVENT), "receipt_id": str(uuid4()),
    "challenge": "af" * 16, "state": "applied",
    "payload_digest": "c" * 64, "issued_at": NOW,
}
KEY_A = b"mission219-reference-receipt-a-32-bytes-long"
KEY_B = b"mission219-reference-receipt-b-32-bytes-long"
AUDIT = b"mission219-independent-audit-key-long"


def epoch(key_id="receipt-a", key=KEY_A, start=NOW - 500,
          end=NOW + 500, revoked_at=None, purpose="receipt"):
    return KeyEpoch(key_id, purpose, key, start, end, revoked_at)


def verdict(claim, ring=None, **kwargs):
    return verify_versioned_receipt(
        claim, ring=ring or KeyRing("receipt", (epoch(),)),
        source_id=kwargs.get("source_id", FIELDS["source_id"]),
        receiver_id=kwargs.get("receiver_id", FIELDS["receiver_id"]),
        event_id=kwargs.get("event_id", EVENT),
        challenge=kwargs.get("challenge", FIELDS["challenge"]),
        wall_now=kwargs.get("wall_now", NOW),
        authority_now=kwargs.get("authority_now", NOW),
    ).status


class ReferenceTrustBoundaryTests(unittest.TestCase):
    def test_two_epochs_and_rotation_without_fallback(self):
        old = epoch()
        new = epoch("receipt-b", KEY_B, NOW - 30, NOW + 1000)
        ring = KeyRing("receipt", (old, new))
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, old), ring),
                         "verified")
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, new), ring),
                         "verified")
        retired = KeyRing("receipt", (
            epoch("receipt-a", KEY_A, NOW - 500, NOW - 1), new))
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, old), retired),
                         "inactive_key")
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, new), retired),
                         "verified")

    def test_revocation_is_fail_closed_even_for_previously_valid_claim(self):
        revoked = epoch(revoked_at=NOW)
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, revoked),
                                 KeyRing("receipt", (revoked,))), "revoked_key")
        unknown = epoch("unknown-key")
        self.assertEqual(verdict(sign_versioned_receipt(FIELDS, unknown)),
                         "unknown_key")

    def test_future_issued_claim_cannot_cross_scheduled_revocation(self):
        scheduled = epoch(revoked_at=NOW + 5)
        claim = sign_versioned_receipt(
            dict(FIELDS, issued_at=NOW + 8), scheduled)
        self.assertEqual(verdict(claim, KeyRing("receipt", (scheduled,))),
                         "revoked_key")

    def test_key_substitution_mac_tampering_and_wrong_scope(self):
        signed = sign_versioned_receipt(FIELDS, epoch())
        self.assertEqual(verdict(signed, source_id="forged-source"),
                         "scope_conflict")
        self.assertEqual(verdict(signed, receiver_id="other-receiver"),
                         "scope_conflict")
        self.assertEqual(verdict(signed, event_id=uuid4()), "scope_conflict")
        self.assertEqual(verdict(signed, challenge="ee" * 16),
                         "challenge_mismatch")
        self.assertEqual(verdict(dict(signed, key_id="receipt-b"),
                                 KeyRing("receipt", (
                                     epoch(), epoch("receipt-b", KEY_B)))),
                         "unverifiable")
        self.assertEqual(verdict(dict(signed, state="missing")),
                         "unverifiable")
        self.assertEqual(verdict(dict(signed, mac="0" * 64)),
                         "unverifiable")

    def test_time_authority_mismatch_and_untrusted_types(self):
        signed = sign_versioned_receipt(FIELDS, epoch())
        for t in (NOW + 11, NOW - 11):
            self.assertEqual(verdict(signed, authority_now=t),
                             "clock_untrusted")
        self.assertEqual(verdict(signed, authority_now=True),
                         "clock_untrusted")
        self.assertFalse(clock_consistent(NOW, NOW + 11))
        self.assertTrue(clock_consistent(NOW, NOW + 10))
        self.assertEqual(verdict(signed, wall_now=NOW + 121,
                                 authority_now=NOW + 121), "expired")
        self.assertEqual(verdict(signed, wall_now=NOW - 11,
                                 authority_now=NOW - 11), "future")

    def test_purpose_separation_weak_keys_and_misconfiguration(self):
        with self.assertRaises(ValueError):
            epoch(key=b"short")
        with self.assertRaises(ValueError):
            KeyRing("receipt", (epoch(), epoch()))
        with self.assertRaises(ValueError):
            KeyRing("receipt", (epoch(purpose="audit"),))
        with self.assertRaises(ValueError):
            KeyRing("receipt", ())
        with self.assertRaises(ValueError):
            enforce_key_separation(KeyRing("receipt", (epoch(),)),
                                   KeyRing("audit", (
                                       epoch(purpose="audit"),)))
        enforce_key_separation(KeyRing("receipt", (epoch(),)),
                               KeyRing("audit", (
                                   epoch("audit-1", AUDIT, purpose="audit"),)))

    def test_compromised_active_key_can_forge_missing_state(self):
        # This intentionally exposes the LIMIT of shared-key authentication:
        # a holder of the genuine active key may sign a false observation.
        false_missing = dict(FIELDS, state="missing", payload_digest=None)
        forged = sign_versioned_receipt(false_missing, epoch())
        self.assertEqual(verdict(forged), "verified")
        # Explicit revocation changes the result. It cannot undo past effects.
        ring = KeyRing("receipt", (epoch(revoked_at=NOW),))
        self.assertEqual(verdict(forged, ring), "revoked_key")


if __name__ == "__main__":
    unittest.main(verbosity=2)

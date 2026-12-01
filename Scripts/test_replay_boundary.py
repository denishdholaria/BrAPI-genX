#!/usr/bin/env python3
"""Mission 212 reference security-boundary mutation tests (no deployment)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from brapi_genx.replay_boundary import AccessDenied, BoundIdentity, ReplayBoundary, VerifiedActor


class SpyStore:
    def __init__(self):
        self.calls = []

    def claim(self, identity, fingerprint):
        self.calls.append(("claim", identity, fingerprint))
        return {"private_result": "stored"}, "replay"

    def get(self, identity):
        self.calls.append(("get", identity))
        return {"private_result": "stored"}


class ReplayBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.actor = VerifiedActor(uuid4(), uuid4(), uuid4())
        self.store = SpyStore()
        self.credential_map = {"valid": self.actor}
        self.operation_allowed = True
        self.result_allowed = True
        self.callback_counts = [0, 0, 0]

        def authenticate(token):
            self.callback_counts[0] += 1
            return self.credential_map[token]

        def op_access(actor, operation):
            self.callback_counts[1] += 1
            return self.operation_allowed

        def result_access(actor, operation):
            self.callback_counts[2] += 1
            return self.result_allowed

        self.boundary = ReplayBoundary(self.store, authenticate, op_access, result_access)
        self.op = "genxSubmitAsyncJob"
        self.key = "some-replay-key"

    def claim(self, token="valid", fingerprint="fp1"):
        return self.boundary.claim(token, self.op, self.key, fingerprint)

    def test_allow_claim_and_get_bind_identity_to_verified_context(self):
        self.assertEqual(self.claim()[1], "replay")
        self.assertEqual(self.boundary.get("valid", self.op, self.key)["private_result"], "stored")
        self.assertEqual(self.callback_counts, [2, 2, 2])
        identity = self.store.calls[0][1]
        self.assertEqual(identity.as_tuple(), (*[str(x) for x in (
            self.actor.tenant_id, self.actor.client_id, self.actor.principal_id)],
            self.op, self.key))
        self.assertIsInstance(identity, BoundIdentity)

    def assert_uniform_denial(self, callback):
        previous = len(self.store.calls)
        with self.assertRaises(AccessDenied) as ex:
            callback()
        self.assertEqual(str(ex.exception), "request not authorized")
        self.assertEqual(previous, len(self.store.calls))

    def test_denied_credentials_do_not_probe_existence(self):
        self.assert_uniform_denial(lambda: self.claim("unknown"))
        self.assert_uniform_denial(lambda: self.boundary.get("unknown", self.op, self.key))
        self.assertEqual(self.callback_counts, [2, 0, 0])

    def test_permission_revocation_is_rechecked_on_every_attempt(self):
        self.claim()
        self.operation_allowed = False
        self.assert_uniform_denial(self.claim)
        self.assert_uniform_denial(lambda: self.claim(fingerprint="different"))
        self.assert_uniform_denial(lambda: self.boundary.get("valid", self.op, self.key))
        self.assertEqual(len(self.store.calls), 1)

    def test_result_revocation_blocks_replay_conflict_and_read(self):
        self.claim()
        self.result_allowed = False
        self.assert_uniform_denial(self.claim)
        self.assert_uniform_denial(lambda: self.claim(fingerprint="other"))
        self.assert_uniform_denial(lambda: self.boundary.get("valid", self.op, self.key))
        self.assertEqual(len(self.store.calls), 1)

    def test_malformed_or_truthy_permission_decisions_fail_closed(self):
        for value in (None, "true", 1, [], {}, False):
            with self.subTest(value=value):
                self.operation_allowed = value
                self.assert_uniform_denial(self.claim)
        self.operation_allowed = True
        for value in (None, "true", 1, [], {}, False):
            with self.subTest(value=value):
                self.result_allowed = value
                self.assert_uniform_denial(self.claim)

    def test_invalid_actor_and_provider_failure_are_not_disclosed(self):
        self.credential_map["badactor"] = "not-a-verified-actor"
        self.assert_uniform_denial(lambda: self.claim("badactor"))
        self.credential_map["partial"] = VerifiedActor("tenant", self.actor.client_id, self.actor.principal_id)
        self.assert_uniform_denial(lambda: self.claim("partial"))

    def test_missing_context_or_fingerprint_fails(self):
        for invalid in ("", "  ", None, 5, ["test"]):
            with self.subTest(invalid=invalid):
                self.assert_uniform_denial(lambda: self.boundary.get("valid", invalid, self.key))
                self.assert_uniform_denial(lambda: self.boundary.get("valid", self.op, invalid))
        self.assert_uniform_denial(lambda: self.claim(fingerprint=""))

    def test_cross_tenant_context_is_not_overridden_by_client(self):
        other = VerifiedActor(uuid4(), self.actor.client_id, self.actor.principal_id)
        self.credential_map["other"] = other
        self.claim()
        self.boundary.claim("other", self.op, self.key, "fp1")
        self.assertNotEqual(self.store.calls[0][1].tenant_id, self.store.calls[1][1].tenant_id)
        self.assertEqual(self.store.calls[0][1].idempotency_key, self.store.calls[1][1].idempotency_key)

    def test_missing_callback_or_store_rejected_at_construction(self):
        with self.assertRaises(ValueError):
            ReplayBoundary(self.store, None, lambda a, o: True, lambda a, o: True)
        with self.assertRaises(ValueError):
            ReplayBoundary(object(), lambda _: self.actor, lambda a, o: True, lambda a, o: True)


if __name__ == "__main__":
    unittest.main(verbosity=2)

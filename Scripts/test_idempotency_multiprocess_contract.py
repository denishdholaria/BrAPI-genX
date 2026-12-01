#!/usr/bin/env python3
"""Mission 209: guardrails for real-database evidence without database access."""
from __future__ import annotations
import unittest
import verify_idempotency_multiprocess as runner


class MultiprocessIdempotencyContractTests(unittest.TestCase):
    def test_requires_explicit_disposable_opt_in(self):
        for env in (
            {}, {runner.DSN_ENV: "postgresql://example/real"},
            {runner.ISOLATION_ENV: "1"},
            {runner.ISOLATION_ENV: "yes", runner.DSN_ENV: "postgresql://example"}):
            with self.subTest(env=env):
                with self.assertRaisesRegex(ValueError, "disposable PostgreSQL"):
                    runner.check_disposable_environment(env)
        runner.check_disposable_environment({
            runner.ISOLATION_ENV: "1", runner.DSN_ENV: "postgresql://test/isolated"})

    def test_unique_scoped_identity_and_preserved_override(self):
        identity = runner.new_identity("pinned", "sample")
        self.assertEqual("m209-pinned-sample", identity["key"])
        self.assertEqual("genxSubmitAsyncJob", identity["operation"])
        for dimension in ("tenant", "client", "principal"):
            self.assertEqual(36, len(identity[dimension]))
        modified = runner.new_identity("pinned", "sample", tenant="override")
        self.assertEqual("override", modified["tenant"])

    def test_competing_process_status_is_not_weakened(self):
        runner.assert_dispositions([
            {"disposition": "acquired"}, {"disposition": "in_progress"}],
            ["in_progress", "acquired"])
        for wrong in (
            [{"disposition": "acquired"}, {"disposition": "acquired"}],
            [{"disposition": "replay"}, {"disposition": "in_progress"}],
            [{"disposition": "acquired"}],
        ):
            with self.subTest(wrong=wrong), self.assertRaises(AssertionError):
                runner.assert_dispositions(wrong, ["acquired", "in_progress"])

    def test_worker_protocol_exposes_claim_tokens_and_structured_lost_ownership(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parent / "verify_idempotency_multiprocess.py").read_text(
            encoding="utf-8")
        self.assertIn('"leaseToken": str(rec.lease_token)', source)
        self.assertIn('uuid.UUID(payload["leaseToken"])', source)
        self.assertIn('LeaseOwnershipLostError as exc', source)
        self.assertIn('"error": exc.code', source)
        self.assertIn('choices=("claim", "complete", "fail", "get")', source)
        self.assertIn("same-owner-stale-complete-fail-forged-token-and-raw-readback", source)
        self.assertIn("strict-expiry-before-takeover-and-recovery", source)

    def test_worker_payload_scopes_fingerprint_and_lease_owner(self):
        identity = runner.new_identity("pinned", "sample")
        data = runner.make_payload(identity, fingerprint="fp-xyz", owner="proc-2",
                                   lease=4)
        self.assertEqual("fp-xyz", data["fingerprint"])
        self.assertEqual("proc-2", data["owner"])
        self.assertEqual(4, data["leaseSeconds"])
        self.assertIs(data["identity"], identity)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Mission 221: mutate source-defined recovery resolution without security claims."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import check_d22_recovery_reachability as reach


MARKER_FILES = (
    "Specification/BrAPI-GenX/DECISIONS.md",
    "docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md",
    "docs/governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md",
    "docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md",
    "docs/assessment/BRAPI-GENX-MISSION-219-TRUST-KEY-CLOCK-THREAT-MODEL.md",
)


class ReachabilityTests(unittest.TestCase):
    def test_expected_legacy_resolution_is_source_derived(self):
        found = reach.build_inventory()
        self.assertEqual(found["status"], "draft-unapproved")
        self.assertEqual(found["runtimeProof"], "absent")
        self.assertEqual(found["productionCoverage"], "unassessed")
        self.assertEqual(len(found["routes"]), 7)
        self.assertEqual(len({x["routeId"] for x in found["routes"]}), 7)
        self.assertEqual(json.loads(json.dumps(found)), found)
        routes = {x["routeId"]: x for x in found["routes"]}
        self.assertEqual(routes["inherited-content-only"]["definedIn"],
                         "ReferenceReceiptEvidence")
        self.assertEqual(routes["guarded-override"]["resolution"],
                         "denied-by-subclass")
        self.assertEqual(routes["base-qualified-signed-review"]["definedIn"],
                         "ReferenceProvenanceReview")
        self.assertEqual(routes["separate-coordinator"]["definedIn"],
                         "ReferenceRecovery")

    def temporary_sources(self, folder):
        root = Path(folder)
        for rel in (*reach.SOURCES.values(), *MARKER_FILES):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((reach.ROOT / rel).read_text(encoding="utf-8"),
                            encoding="utf-8")
        return root

    def mutate(self, root, rel, before, after):
        path = root / rel
        original = path.read_text(encoding="utf-8")
        self.assertIn(before, original)
        path.write_text(original.replace(before, after, 1), encoding="utf-8")
        return original

    def test_moved_parent_or_inherited_method_drift_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.temporary_sources(folder)
            path = reach.SOURCES["ReferenceTrustBoundaryReview"]
            original = self.mutate(
                root, path,
                "class ReferenceTrustBoundaryReview(ReferenceProvenanceReview):",
                "class ReferenceTrustBoundaryReview(ReferenceReceiptEvidence):",
            )
            with self.assertRaisesRegex(ValueError, "base hierarchy drift"):
                reach.build_inventory(root)
            (root / path).write_text(original, encoding="utf-8")
            self.assertEqual(len(reach.build_inventory(root)["routes"]), 7)

            path = reach.SOURCES["ReferenceReceiptEvidence"]
            original = self.mutate(root, path, "def operator_review_verified(",
                                   "def operator_review_hidden(")
            with self.assertRaisesRegex(ValueError,
                                        "method resolution drift|entrypoint changed"):
                reach.build_inventory(root)
            (root / path).write_text(original, encoding="utf-8")

    def test_missing_subclass_rejection_or_new_bypass_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.temporary_sources(folder)
            path = reach.SOURCES["ReferenceTrustBoundaryReview"]
            original = self.mutate(
                root, path,
                'raise CoordinationRejected("guarded reference review required")',
                'return "unsafe acceptance"',
            )
            with self.assertRaisesRegex(ValueError, "rejection vanished"):
                reach.build_inventory(root)
            (root / path).write_text(original, encoding="utf-8")

            self.mutate(
                root, path,
                '        raise CoordinationRejected("guarded reference review required")',
                '        raise CoordinationRejected("guarded reference review required")\n'
                '    def operator_review_emergency(self):\n'
                '        return "unexpected"',
            )
            with self.assertRaisesRegex(ValueError, "uninventoried"):
                reach.build_inventory(root)

    def test_removing_pending_requeue_evidence_is_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.temporary_sources(folder)
            path = reach.SOURCES["ReferenceProvenanceReview"]
            self.mutate(root, path, "SET state='pending',", "SET state='held',")
            with self.assertRaisesRegex(ValueError, "state-update witness changed"):
                reach.build_inventory(root)

    def test_d22_deferral_marker_removal_is_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.temporary_sources(folder)
            self.mutate(root, "Specification/BrAPI-GenX/DECISIONS.md",
                        "D-22 remains deferred", "D-22 is fully approved")
            with self.assertRaisesRegex(ValueError, "decision source drift"):
                reach.build_inventory(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)

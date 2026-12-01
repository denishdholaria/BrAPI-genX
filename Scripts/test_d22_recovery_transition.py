#!/usr/bin/env python3
"""Mission 220: mutation tests for deferred security-policy/migration candidates.

These assertions protect classification and source inventory ONLY. They do
not exercise security credentials or prove any deployed authorization.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import unittest

import check_d22_recovery_transition as gate


class D22TransitionGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = gate.load_candidate()

    def rejected(self, mutate):
        altered = copy.deepcopy(self.document)
        mutate(altered)
        with self.assertRaises(ValueError):
            gate.validate_candidate(altered)

    def test_complete_deferred_baseline(self):
        self.assertTrue(gate.validate_candidate(self.document))
        self.assertTrue(gate.validate_sources())
        self.assertEqual(5, len(self.document["decisions"]))
        self.assertEqual(7, len(self.document["entrypoints"]))
        self.assertEqual(5, len(self.document["phases"]))
        self.assertEqual({"pending-maintainer"},
                         {x["ownerApproval"] for x in self.document["decisions"]})

    def test_approval_and_runtime_claims_rejected(self):
        for key, value in (
            ("status", "ratified"), ("status", "accepted"),
            ("ownerDecisionRequired", False), ("runtimeProof", "passed"),
            ("externalConformance", "verified"),
            ("evidenceClass", "deployed-security"),
            ("normativeChange", True), ("schemaVersion", True),
            ("schemaVersion", 2), ("decisionId", "D-24"),
            ("baselineCommit", "unreviewed"), ("scope", "production"),
        ):
            with self.subTest(key=key, value=value):
                self.rejected(lambda doc: doc.update({key: value}))
        self.rejected(lambda doc: doc.update(authorizedBy="maintainer"))
        self.rejected(lambda doc: doc.pop("caseSemantics"))

    def test_each_decision_is_complete_and_not_approved(self):
        for i in range(5):
            with self.subTest(decision=i):
                self.rejected(lambda d: d["decisions"].pop(i))
                self.rejected(lambda d: d["decisions"][i].update(
                    ownerApproval="approved"))
                self.rejected(lambda d: d["decisions"][i].update(id="D-22-Z"))
                self.rejected(lambda d: d["decisions"][i].update(
                    requiredEvidence=[]))
                self.rejected(lambda d: d["decisions"][i].update(
                    alternativeOptions=["only-one"]))
                self.rejected(lambda d: d["decisions"][i].update(
                    deploymentCondition=""))
        self.rejected(lambda d: d["decisions"].reverse())

    def test_legacy_methods_cannot_disappear_or_claim_retirement(self):
        for i in range(7):
            with self.subTest(entrypoint=i):
                self.rejected(lambda d: d["entrypoints"].pop(i))
                self.rejected(lambda d: d["entrypoints"][i].update(
                    method="no-longer-callable"))
                self.rejected(lambda d: d["entrypoints"][i].update(
                    candidateDisposition="retired-production"))
                self.rejected(lambda d: d["entrypoints"][i].update(
                    access="blocked"))
                self.rejected(lambda d: d["entrypoints"][i].update(
                    nonGuarantee=""))
        self.rejected(lambda d: d["entrypoints"].reverse())

    def test_cutover_and_retirement_not_activated_by_fixture(self):
        for i in range(1, 5):
            with self.subTest(stage=i):
                self.rejected(lambda d: d["phases"][i].update(
                    status="enabled"))
                self.rejected(lambda d: d["phases"][i].update(
                    status="approved"))
                self.rejected(lambda d: d["phases"][i].update(
                    exitEvidence=[]))
        self.rejected(lambda d: d["phases"][0].update(status="completed"))
        self.rejected(lambda d: d["phases"].pop())

    def test_duplicate_json_keys_fail_before_validation(self):
        contents = gate.CANDIDATE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.json"
            path.write_text(contents.replace(
                '"status": "draft-not-authorized",',
                '"status": "draft-not-authorized", "status": "approved",',
                1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON property"):
                gate.load_candidate(path)
            path.write_text(contents.replace(
                '"ownerApproval": "pending-maintainer",',
                '"ownerApproval": "pending-maintainer", "ownerApproval": "approved",',
                1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON property"):
                gate.load_candidate(path)

    def test_source_method_deletion_and_new_unlisted_method_fail(self):
        paths = {row[0] for row in gate.ENTRYPOINTS}
        marker_files = (
            "Specification/BrAPI-GenX/DECISIONS.md",
            "docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md",
            "docs/governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md",
            "docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md",
            "docs/assessment/BRAPI-GENX-MISSION-219-TRUST-KEY-CLOCK-THREAT-MODEL.md",
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for rel in (*paths, *marker_files):
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text((gate.ROOT / rel).read_text(encoding="utf-8"),
                               encoding="utf-8")
            self.assertTrue(gate.validate_sources(root))

            path = root / "src/brapi_genx/reference_recovery.py"
            original = path.read_text(encoding="utf-8")
            path.write_text(original.replace("def operator_review(", "def renamed_review(", 1),
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "entrypoint changed"):
                gate.validate_sources(root)
            path.write_text(original, encoding="utf-8")

            path = root / "src/brapi_genx/reference_trust_review.py"
            original = path.read_text(encoding="utf-8")
            # A newly introduced review endpoint must be inventoried.
            path.write_text(original + "\n    def operator_review_emergency(self):\n        pass\n",
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "uninventoried"):
                gate.validate_sources(root)
            path.write_text(original, encoding="utf-8")

            path = root / "Specification/BrAPI-GenX/DECISIONS.md"
            original = path.read_text(encoding="utf-8")
            path.write_text(original.replace("D-22 remains deferred", "D-22 approved"),
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "decision source drift"):
                gate.validate_sources(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)

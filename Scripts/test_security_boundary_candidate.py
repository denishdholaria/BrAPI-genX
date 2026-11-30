#!/usr/bin/env python3
"""Mission 208: fail-closed decision evidence and provenance mutation tests."""
from __future__ import annotations
import copy
from pathlib import Path
import tempfile
import unittest

import check_security_boundary_candidate as guard


class SecurityBoundaryCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = guard.load_candidate()

    def invalid(self, mutate):
        changed = copy.deepcopy(self.document)
        mutate(changed)
        with self.assertRaises(ValueError):
            guard.validate_candidate(changed)

    def test_original_candidate_is_draft_and_complete(self):
        self.assertTrue(guard.validate_candidate(self.document))
        self.assertTrue(guard.validate_sources())
        self.assertEqual(22, len(self.document["scenarios"]))
        self.assertEqual(
            4, sum(x["basis"] == "D-24" for x in self.document["scenarios"]))
        self.assertEqual(
            18, sum(x["basis"] == "D-22" for x in self.document["scenarios"]))

    def test_approval_and_runtime_claims_cannot_be_forged(self):
        for field, value in (
                ("status", "ratified"),
                ("status", "approved"),
                ("runtimeProof", "verified"),
                ("externalConformance", "pass"),
                ("normativeChange", True),
                ("ownerDecisionRequired", False),
                ("decisionId", "D-24"),
                ("evidenceClass", "authenticated-conformance"),
                ("baselineCommit", "unreviewed"),
                ("schemaVersion", True),
                ("schemaVersion", 2)):
            with self.subTest(field=field, value=value):
                self.invalid(lambda doc: doc.update({field: value}))

    def test_missing_and_invented_scenarios_fail(self):
        for index in range(len(guard.EXPECTED_CASES)):
            with self.subTest(index=index):
                self.invalid(lambda doc: doc["scenarios"].pop(index))
                self.invalid(lambda doc: doc["scenarios"].append(
                    copy.deepcopy(doc["scenarios"][index])))
                for field, changed in (
                        ("id", "AUTH-99"), ("basis", "D-24" if index < 18 else "D-22"),
                        ("candidateExpectedOutcome", "allow-without-checks"),
                        ("dimension", "synthetic"), ("condition", "weakened")):
                    self.invalid(lambda doc: doc["scenarios"][index].update(
                        {field: changed}))
        self.invalid(lambda doc: doc["scenarios"].reverse())

    def test_unknown_fields_missing_sources_and_unreviewed_approval_fail(self):
        self.invalid(lambda d: d.update(authorizedBy="maintainer"))
        self.invalid(lambda d: d.pop("caseSemantics"))
        self.invalid(lambda d: d["scenarios"][0].update(
            enforcementStatus="passed"))
        self.invalid(lambda d: d["scenarios"][1].pop("basis"))
        self.invalid(lambda d: d["sourceReferences"].pop())
        self.invalid(lambda d: d["sourceReferences"].append("docs/approval.md"))
        self.invalid(lambda d: d.update(
            caseSemantics="This security contract is enforced in production."))

    def test_duplicate_yaml_keys_are_rejected_before_policy_parse(self):
        initial = guard.CANDIDATE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "candidate.yaml"
            file.write_text(initial + "\nstatus: ratified\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "repeated"):
                guard.load_candidate(file)
            file.write_text(initial.replace(
                "    basis: D-22", "    basis: D-22\n    basis: D-24", 1),
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "repeated"):
                guard.load_candidate(file)

    def test_source_evidence_removal_is_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for source in (*guard.EXPECTED_SOURCES,
                           "Specification/BrAPI-GenX/Conformance/fixtures/serverinfov3.json"):
                path = root / source
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text((guard.ROOT / source).read_text(encoding="utf-8"),
                                encoding="utf-8")
            self.assertTrue(guard.validate_sources(root))
            for source, marker in (
                    (guard.EXPECTED_SOURCES[0], "D-22 remains deferred"),
                    (guard.EXPECTED_SOURCES[3], "D-22 remains **open**"),
                    (guard.EXPECTED_SOURCES[4], "Bearer tokens are accepted and ignored"),
                    (guard.EXPECTED_SOURCES[2], "Scopes issued or required under this profile")):
                path = root / source
                current = path.read_text(encoding="utf-8")
                path.write_text(current.replace(marker, "unsupported claim"),
                                encoding="utf-8")
                with self.subTest(source=source):
                    with self.assertRaisesRegex(ValueError, "security evidence drift"):
                        guard.validate_sources(root)
                path.write_text(current, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()

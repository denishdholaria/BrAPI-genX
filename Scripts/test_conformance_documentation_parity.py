#!/usr/bin/env python3
"""Mission 207: corrupt registry, README and workflow to prove guard fails."""
from __future__ import annotations
import copy
from pathlib import Path
import unittest
import yaml
from check_conformance_documentation_parity import (
    README, PROBES, WORKFLOW, validate_parity,
    REQUIRED_QUERY_HARDENING,
)

class ConformanceDocumentationParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = README.read_text(encoding="utf-8")
        cls.probes = yaml.safe_load(PROBES.read_text(encoding="utf-8"))["probes"]
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_true_registry_and_evidence_pass(self):
        result = validate_parity(self.readme, self.probes, self.workflow)
        self.assertEqual({"registered": 61, "static": 21, "live": 40,
                          "query_hardening": 12}, result)

    def test_every_missing_required_probe_fails(self):
        for code in REQUIRED_QUERY_HARDENING:
            with self.subTest(probe=code):
                truncated = [p for p in copy.deepcopy(self.probes)
                             if p["id"] != code]
                with self.assertRaises(ValueError):
                    validate_parity(self.readme, truncated, self.workflow)

    def test_readme_stale_counts_and_ranges_fail(self):
        for old, new in (
                ("61 probes", "60 probes"),
                ("21 static", "22 static"),
                ("40 live", "39 live"),
                ("L-01…L-40", "L-01…L-28"),
                ("L-29 is now registered", "L-29 is not registered"),
                ("L-40 (cross-runtime Model query", "L-39 (cross-runtime Model query"),
        ):
            with self.subTest(old=old):
                self.assertIn(old, self.readme)
                with self.assertRaises(ValueError):
                    validate_parity(self.readme.replace(old, new), self.probes,
                                    self.workflow)

    def test_each_mandatory_execution_surface_fails_if_removed(self):
        lines = self.workflow.splitlines(keepends=True)
        snippets = (
            "independent-runtime-differential:",
            "live-reference-conformance:",
            "static-conformance:",
            "--only L-40",
            "Scripts/verify_telemetry_boundary_source_integrity.py",
            "run: python Scripts/check_conformance_documentation_parity.py",
        )
        for snippet in snippets:
            with self.subTest(snippet=snippet):
                damaged = "".join(line for line in lines if snippet not in line)
                with self.assertRaises(ValueError):
                    validate_parity(self.readme, self.probes, damaged)

    def test_mutated_probe_fails_even_when_count_is_unchanged(self):
        altered = copy.deepcopy(self.probes)
        target = next(p for p in altered if p["id"] == "L-40")
        target["calls"][-1]["assert"] = {"status": 200}
        with self.assertRaises(ValueError):
            validate_parity(self.readme, altered, self.workflow)

if __name__ == "__main__":
    unittest.main()

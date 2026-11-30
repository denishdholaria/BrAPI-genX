#!/usr/bin/env python3
"""Mission 198: enforce the mandatory L-33 Variant Matrix duplicate-query set."""
from __future__ import annotations
import copy
from pathlib import Path
from unittest import mock
import unittest
import yaml
import checkGenXConformance as checker

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"


class MatrixDuplicateQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-33")

    def test_exact_registered_corpus(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(16, len(cls_paths := checker.DUPLICATE_MATRIX_LIST_QUERY_PATHS))
        self.assertEqual([("GET", p, {"status": 400}) for p in cls_paths],
                         [(s["method"], s["path"], s["assert"]) for s in self.probe["calls"]])

    def test_dropped_probe_fails_closed(self):
        changed = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-33"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(changed)

    def test_every_step_method_path_and_assertion_are_mandatory(self):
        for index in range(len(self.probe["calls"])):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-33")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-33"):
                    checker.validate_probe_manifest(changed)
                for field, value in (("method", "POST"),
                                     ("path", "/variantmatrices?format=VCF"),
                                     ("assert", {"status": 200})):
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == "L-33")["calls"][index][field] = value
                    with self.assertRaisesRegex(ValueError, "probe L-33"):
                        checker.validate_probe_manifest(changed)

    def exercise(self, wrong_index=None, wrong_status=200):
        seen = []
        def fake_http(_server, method, path, body=None, token=None):
            seen.append((method, path))
            status = wrong_status if len(seen) - 1 == wrong_index else 400
            return status, {"metadata": {}, "result": {"data": []}}
        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_http):
            checker.run_live_probe("http://example.test/genx/v1", self.probe,
                                   {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, seen

    def test_runner_visits_all_cases(self):
        failures, seen = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual([("GET", path) for path in checker.DUPLICATE_MATRIX_LIST_QUERY_PATHS], seen)

    def test_runner_rejects_success_and_server_error_at_any_step(self):
        for index in range(len(self.probe["calls"])):
            for status in (200, 500):
                with self.subTest(index=index, status=status):
                    failures, seen = self.exercise(index, status)
                    self.assertEqual(1, failures)
                    self.assertEqual(index + 1, len(seen))


if __name__ == "__main__":
    unittest.main()

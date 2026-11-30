#!/usr/bin/env python3
"""Mission 197: fail-closed L-32 Variable Terms scalar-query multiplicity."""
from __future__ import annotations

import copy
from pathlib import Path
from unittest import mock
import unittest

import yaml
import checkGenXConformance as checker

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "Specification" / "BrAPI-GenX" / "Conformance"


class DuplicateVariableTermQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))
        cls.probes = doc["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-32")

    def test_mandatory_registered_negative_corpus(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(
            [("GET", path, {"status": 400})
             for path in checker.DUPLICATE_VARIABLE_TERM_QUERY_PATHS],
            [(step["method"], step["path"], step["assert"])
             for step in self.probe["calls"]])
        self.assertEqual(20, len(self.probe["calls"]))

    def test_removing_registered_probe_fails_closed(self):
        other = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-32"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(other)

    def test_each_negative_step_must_retain_method_path_and_status(self):
        for index in range(len(self.probe["calls"])):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-32")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-32"):
                    checker.validate_probe_manifest(changed)
                for field, replacement in (
                    ("method", "DELETE"),
                    ("path", "/variable-terms?status=active"),
                    ("assert", {"status": 200}),
                ):
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == "L-32")["calls"][
                        index][field] = replacement
                    with self.assertRaisesRegex(ValueError, "probe L-32"):
                        checker.validate_probe_manifest(changed)

    def run_mocked_probe(self, wrong_index=None, wrong_status=200):
        seen = []

        def fake_http(_server, method, path, body=None, token=None):
            seen.append((method, path))
            status = wrong_status if len(seen) - 1 == wrong_index else 400
            return status, {"metadata": {}, "result": {"data": []}}

        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_http):
            checker.run_live_probe(
                "http://example.test/genx/v1", self.probe,
                {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, seen

    def test_runner_executes_every_negative_request(self):
        failures, seen = self.run_mocked_probe()
        self.assertEqual(0, failures)
        self.assertEqual(
            [("GET", path) for path in checker.DUPLICATE_VARIABLE_TERM_QUERY_PATHS],
            seen)

    def test_runner_fails_on_any_success_or_unexpected_server_error(self):
        for index in range(len(self.probe["calls"])):
            for status in (200, 500):
                with self.subTest(index=index, status=status):
                    failures, seen = self.run_mocked_probe(index, status)
                    self.assertEqual(1, failures)
                    self.assertEqual(index + 1, len(seen))


if __name__ == "__main__":
    unittest.main()

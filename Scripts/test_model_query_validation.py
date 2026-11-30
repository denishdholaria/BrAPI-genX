#!/usr/bin/env python3
"""Mission 195: fail-closed L-30 duplicate Model Registry query assurance."""
from __future__ import annotations

import copy
from pathlib import Path
from unittest import mock
import unittest

import yaml
import checkGenXConformance as checker

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "Specification" / "BrAPI-GenX" / "Conformance"


class DuplicateModelListProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        document = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))
        cls.probes = document["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-30")

    def test_all_duplicate_queries_are_mandatory(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(
            list(checker.DUPLICATE_MODEL_LIST_QUERY_PATHS),
            [step["path"] for step in self.probe["calls"]])
        self.assertTrue(all(
            step["method"] == "GET" and step["assert"] == {"status": 400}
            for step in self.probe["calls"]))

    def test_probe_cannot_be_removed(self):
        probes = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-30"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(probes)

    def mutate(self, index, action):
        probes = copy.deepcopy(self.probes)
        step = next(p for p in probes if p["id"] == "L-30")["calls"][index]
        action(step)
        with self.assertRaisesRegex(ValueError, "probe L-30"):
            checker.validate_probe_manifest(probes)

    def test_every_registered_case_cannot_be_deleted_or_weakened(self):
        for index in range(len(checker.DUPLICATE_MODEL_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                probes = copy.deepcopy(self.probes)
                next(p for p in probes if p["id"] == "L-30")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-30"):
                    checker.validate_probe_manifest(probes)
                self.mutate(index, lambda step: step.update(
                    path="/models?status=active"))
                self.mutate(index, lambda step: step.update(method="DELETE"))
                self.mutate(index, lambda step: step.update(
                    {"assert": {"status": 200}}))

    def exercise(self, wrong_index=None):
        calls = []

        def fake_http(_server, method, path, body=None, token=None):
            calls.append((method, path))
            status = 200 if len(calls) - 1 == wrong_index else 400
            return status, {"error": "bad request"} if status == 400 else {
                "metadata": {"pagination": {}}, "result": {"data": []}}

        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_http):
            checker.run_live_probe(
                "http://example.test/genx/v1", self.probe,
                {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, calls

    def test_runner_executes_every_request(self):
        failures, calls = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual(
            [("GET", path) for path in checker.DUPLICATE_MODEL_LIST_QUERY_PATHS],
            calls)

    def test_success_on_any_invalid_request_fails_immediately(self):
        for index in range(len(checker.DUPLICATE_MODEL_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                failures, calls = self.exercise(wrong_index=index)
                self.assertEqual(1, failures)
                self.assertEqual(index + 1, len(calls))


if __name__ == "__main__":
    unittest.main()

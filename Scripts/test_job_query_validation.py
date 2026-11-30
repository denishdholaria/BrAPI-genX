#!/usr/bin/env python3
"""Mission 192: fail-closed L-29 malformed Jobs query evidence."""
from __future__ import annotations

import copy
from pathlib import Path
from unittest import mock
import unittest

import yaml
import checkGenXConformance as checker

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "Specification" / "BrAPI-GenX" / "Conformance"


class InvalidJobQueryProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        document = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))
        cls.probes = document["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-29")

    def test_registered_negative_queries_are_all_mandatory(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(
            list(checker.INVALID_JOB_LIST_QUERY_PATHS),
            [step["path"] for step in self.probe["calls"]])
        self.assertTrue(all(
            step["method"] == "GET" and step["assert"] == {"status": 400}
            for step in self.probe["calls"]))

    def mutate(self, index, change):
        probes = copy.deepcopy(self.probes)
        step = next(p for p in probes if p["id"] == "L-29")["calls"][index]
        change(step)
        with self.assertRaises(ValueError) as caught:
            checker.validate_probe_manifest(probes)
        return str(caught.exception)

    def test_cannot_remove_registered_probe(self):
        probes = copy.deepcopy(self.probes)
        probes[:] = [p for p in probes if p["id"] != "L-29"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(probes)

    def test_cannot_remove_any_negative_request(self):
        for index in range(len(checker.INVALID_JOB_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                probes = copy.deepcopy(self.probes)
                next(p for p in probes if p["id"] == "L-29")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-29"):
                    checker.validate_probe_manifest(probes)

    def test_cannot_change_negative_paths(self):
        for index in range(len(checker.INVALID_JOB_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                self.assertIn(
                    "probe L-29",
                    self.mutate(index, lambda step: step.update(
                        path="/jobs?status=COMPLETED")))

    def test_cannot_change_negative_methods(self):
        for index in range(len(checker.INVALID_JOB_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                self.assertIn(
                    "probe L-29",
                    self.mutate(index, lambda step: step.update(method="DELETE")))

    def test_cannot_disable_error_assertion(self):
        for index in range(len(checker.INVALID_JOB_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                self.assertIn(
                    "probe L-29",
                    self.mutate(index, lambda step:
                        step.update({"assert": {"status": 200}})))

    def test_cannot_replace_with_unknown_assertion(self):
        self.assertIn(
            "unknown live assertion",
            self.mutate(0, lambda step:
                step["assert"].update(stauts=400)))

    def exercise(self, wrong_index=None):
        calls = []

        def fake_http(_server, method, path, body=None, token=None):
            calls.append((method, path))
            status = 200 if wrong_index == len(calls) - 1 else 400
            return status, {"error": "bad request"} if status == 400 else {
                "metadata": {"pagination": {}}, "result": {"data": []}}

        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_http):
            checker.run_live_probe(
                "http://example.test/genx/v1", self.probe,
                {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, calls

    def test_live_runner_checks_all_registered_paths(self):
        failures, calls = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual(
            [("GET", path) for path in checker.INVALID_JOB_LIST_QUERY_PATHS],
            calls)

    def test_any_successful_invalid_query_fails(self):
        for index in range(len(checker.INVALID_JOB_LIST_QUERY_PATHS)):
            with self.subTest(index=index):
                failures, calls = self.exercise(wrong_index=index)
                self.assertEqual(1, failures)
                self.assertEqual(index + 1, len(calls))


if __name__ == "__main__":
    unittest.main()

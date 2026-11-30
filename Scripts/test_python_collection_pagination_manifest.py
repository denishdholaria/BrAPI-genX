#!/usr/bin/env python3
"""Mission 203: mandatory exact L-39 bounded collection pagination coverage."""
from __future__ import annotations
import copy
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse
import unittest
import yaml
import checkGenXConformance as checker

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"


class CollectionPaginationManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-39")
        cls.expected = list(checker.PYTHON_COLLECTION_PAGINATION_STEPS)

    def test_exact_exhaustive_manifest_and_proper_telemetry_device(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(115, len(self.expected))
        self.assertEqual(30, sum(s["assert"]["status"] == 200 for s in self.expected))
        self.assertEqual(85, sum(s["assert"]["status"] == 400 for s in self.expected))
        self.assertEqual(self.expected, self.probe["calls"])
        for step in self.expected:
            if step["path"].startswith("/telemetry"):
                self.assertEqual(["station-04"], parse_qs(
                    urlparse(step["path"]).query, keep_blank_values=True)["deviceDbId"])

    def test_missing_probe_fails_closed(self):
        changed = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-39"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(changed)

    def test_every_step_method_path_and_status_is_protected(self):
        for index in range(len(self.expected)):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-39")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-39"):
                    checker.validate_probe_manifest(changed)
                for field, value in (("method", "POST"),
                                     ("path", "/models?page=0"),
                                     ("assert", {"status": 201})):
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == "L-39")["calls"][index][field] = value
                    with self.assertRaisesRegex(ValueError, "probe L-39"):
                        checker.validate_probe_manifest(changed)

    def exercise(self, corrupt=None, wrong_status=None):
        visited = []
        def fake_call(_server, method, path, body=None, token=None):
            visited.append((method, path))
            index = len(visited) - 1
            want = self.expected[index]["assert"]["status"]
            actual = wrong_status if index == corrupt else want
            return actual, {"metadata": {"pagination": {}}, "result": {"data": []}}
        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_call):
            checker.run_live_probe("http://example.test/genx/v1", self.probe,
                                   {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, visited

    def test_runner_exercises_every_exact_path(self):
        failures, visited = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual([("GET", s["path"]) for s in self.expected], visited)

    def test_runner_detects_every_wrong_success_or_failure(self):
        for i, step in enumerate(self.expected):
            wrong = 400 if step["assert"]["status"] == 200 else 200
            with self.subTest(index=i, wrong=wrong):
                failures, visited = self.exercise(i, wrong)
                self.assertEqual(1, failures)
                self.assertEqual(i + 1, len(visited))


if __name__ == "__main__":
    unittest.main()

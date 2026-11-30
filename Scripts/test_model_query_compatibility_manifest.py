#!/usr/bin/env python3
"""Mission 206: fail-closed L-40 Model query normalization and numeric grammar."""
from __future__ import annotations
import copy
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest import mock
import unittest
import yaml
import checkGenXConformance as checker
from genx_test_server import parse_bounded_collection_pagination

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"

class ModelQueryCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-40")
        cls.steps = list(checker.MODEL_QUERY_COMPATIBILITY_STEPS)

    def test_exact_stateful_corpus(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(20, len(self.steps))
        self.assertEqual(self.steps, self.probe["calls"])
        self.assertEqual(7, sum(s.get("assert", {}).get("status") == 200
                                for s in self.steps))
        self.assertEqual(12, sum(s.get("assert", {}).get("status") == 400
                                 for s in self.steps))

    def test_missing_or_weak_probe_fails_closed(self):
        copy_probes = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-40"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(copy_probes)
        for index in range(len(self.steps)):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-40")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-40"):
                    checker.validate_probe_manifest(changed)
                for attr, value in (("method", "DELETE"),
                                    ("path", "/models?status=absent"),
                                    ("assert", {"status": 201})):
                    if attr == "assert" and index == 0:
                        continue
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == "L-40")["calls"][index][attr] = value
                    with self.assertRaisesRegex(ValueError, "probe L-40"):
                        checker.validate_probe_manifest(changed)

    def exercise(self, wrong_index=None, wrong_status=500):
        submitted = {}
        calls = []
        def fake(_server, method, path, body=None, token=None):
            index = len(calls)
            calls.append((method, path))
            if method == "POST":
                submitted.update(copy.deepcopy(body))
                return 200, {"result": copy.deepcopy(submitted)}
            expected_status = self.steps[index]["assert"]["status"]
            status = wrong_status if index == wrong_index else expected_status
            if status != 200:
                return status, {"metadata": {}, "result": {}}
            query = {k: v[0] for k, v in parse_qs(
                urlparse(path).query, keep_blank_values=True).items() if v and v[0] != ""}
            page, size = parse_bounded_collection_pagination(query)
            return status, {
                "metadata": {"pagination": {
                    "currentPage": page, "pageSize": size,
                    "totalCount": 1, "totalPages": 1,
                }},
                "result": {"data": [copy.deepcopy(submitted)]},
            }
        outcome = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake):
            checker.run_live_probe("http://example.test/genx/v1", self.probe,
                                   {"conformance_dir": str(CONF)}, outcome, None, None)
        return outcome.failures, calls

    def test_runner_consumes_registered_corpus(self):
        failures, calls = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual(20, len(calls))
        self.assertEqual("POST", calls[0][0])
        self.assertTrue(all(method == "GET" for method, _ in calls[1:]))

    def test_unexpected_status_at_any_get_fails(self):
        for i, step in enumerate(self.steps[1:], 1):
            wrong = 400 if step["assert"]["status"] == 200 else 200
            with self.subTest(index=i):
                failures, _ = self.exercise(i, wrong)
                self.assertEqual(1, failures)

if __name__ == "__main__":
    unittest.main()

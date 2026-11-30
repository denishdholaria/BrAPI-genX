#!/usr/bin/env python3
"""Mission 201: mandatory L-36 Telemetry decoded query multiplicity assurance."""
from __future__ import annotations
import copy
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse
import unittest
import yaml
import checkGenXConformance as checker

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"


class TelemetryDuplicateQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-36")

    def test_exact_mandatory_corpus_and_valid_device_baseline(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        paths = checker.DUPLICATE_TELEMETRY_QUERY_PATHS
        self.assertEqual(32, len(paths))
        self.assertEqual([("GET", path, {"status": 400}) for path in paths],
                         [(call["method"], call["path"], call["assert"])
                          for call in self.probe["calls"]])
        for path in paths:
            with self.subTest(path=path):
                parsed = parse_qs(urlparse(path).query, keep_blank_values=True)
                self.assertIn("deviceDbId", parsed)
                self.assertTrue(any(parsed["deviceDbId"]))

    def test_missing_probe_fails_closed(self):
        changed = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-36"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(changed)

    def test_every_method_path_status_mandatory(self):
        for index in range(len(self.probe["calls"])):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-36")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-36"):
                    checker.validate_probe_manifest(changed)
                for field, replacement in (
                        ("method", "POST"),
                        ("path", "/telemetry?deviceDbId=station-04"),
                        ("assert", {"status": 200})):
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == "L-36")["calls"][index][field] = replacement
                    with self.assertRaisesRegex(ValueError, "probe L-36"):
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

    def test_runner_executes_all_negative_cases(self):
        failures, seen = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual([("GET", path) for path in checker.DUPLICATE_TELEMETRY_QUERY_PATHS],
                         seen)

    def test_runner_detects_success_and_server_error_everywhere(self):
        for index in range(len(self.probe["calls"])):
            for status in (200, 500):
                with self.subTest(index=index, status=status):
                    failures, seen = self.exercise(index, status)
                    self.assertEqual(1, failures)
                    self.assertEqual(index + 1, len(seen))


if __name__ == "__main__":
    unittest.main()

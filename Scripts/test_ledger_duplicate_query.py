#!/usr/bin/env python3
"""Mission 200: fail-closed L-35 Seed-Lot Ledger scalar-query multiplicity."""
from __future__ import annotations
import copy
from pathlib import Path
from unittest import mock
import unittest
import yaml
import checkGenXConformance as checker

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"


class DuplicateLedgerQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-35")

    def test_exact_mandatory_corpus(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        paths = checker.DUPLICATE_LEDGER_LIST_QUERY_PATHS
        self.assertEqual(12, len(paths))
        self.assertEqual([("GET", path, {"status": 400}) for path in paths],
                         [(s["method"], s["path"], s["assert"]) for s in self.probe["calls"]])

    def test_missing_probe_fails_closed(self):
        probes = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-35"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(probes)

    def test_all_steps_and_fields_mandatory(self):
        for i in range(len(self.probe["calls"])):
            with self.subTest(index=i):
                probes = copy.deepcopy(self.probes)
                next(p for p in probes if p["id"] == "L-35")["calls"].pop(i)
                with self.assertRaisesRegex(ValueError, "probe L-35"):
                    checker.validate_probe_manifest(probes)
                for key, replacement in (("method", "POST"),
                                         ("path", "/seedlots/LOT-200/ledger?entryType=move"),
                                         ("assert", {"status": 200})):
                    probes = copy.deepcopy(self.probes)
                    next(p for p in probes if p["id"] == "L-35")["calls"][i][key] = replacement
                    with self.assertRaisesRegex(ValueError, "probe L-35"):
                        checker.validate_probe_manifest(probes)

    def exercise(self, bad_index=None, bad_status=200):
        seen = []
        def fake_call(_server, method, path, body=None, token=None):
            seen.append((method, path))
            status = bad_status if len(seen) - 1 == bad_index else 400
            return status, {"metadata": {}, "result": {"data": []}}
        result = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_call):
            checker.run_live_probe("http://example.test/genx/v1", self.probe,
                                   {"conformance_dir": str(CONF)}, result, None, None)
        return result.failures, seen

    def test_runner_checks_all_cases(self):
        failures, seen = self.exercise()
        self.assertEqual(0, failures)
        self.assertEqual([("GET", path) for path in checker.DUPLICATE_LEDGER_LIST_QUERY_PATHS],
                         seen)

    def test_runner_detects_success_and_server_errors_at_every_step(self):
        for i in range(len(self.probe["calls"])):
            for status in (200, 500):
                with self.subTest(index=i, status=status):
                    failures, seen = self.exercise(i, status)
                    self.assertEqual(1, failures)
                    self.assertEqual(i + 1, len(seen))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Mission 202: registered, stateful L-37/L-38 item-version multiplicity guards."""
from __future__ import annotations
import copy
from pathlib import Path
from unittest import mock
import unittest
import yaml
import checkGenXConformance as checker

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance"


class VersionedItemProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load((CONF / "probes.yaml").read_text(encoding="utf-8"))["probes"]
        cls.entries = {probe["id"]: probe for probe in cls.probes}

    def test_exact_registered_stateful_sequences(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        for probe_id, required in (
                ("L-37", checker.MODEL_SINGLE_VERSION_QUERY_STEPS),
                ("L-38", checker.VARIABLE_TERM_SINGLE_VERSION_QUERY_STEPS)):
            with self.subTest(probe=probe_id):
                self.assertEqual(list(required), self.entries[probe_id]["calls"])
                self.assertEqual(6, len(required))
                self.assertTrue(required[0].get("capture_model") or
                                required[0].get("capture_term"))
                self.assertEqual({"status": 400}, required[-1]["assert"])

    def test_missing_probe_fails_closed(self):
        for probe_id in ("L-37", "L-38"):
            with self.subTest(probe=probe_id):
                changed = [p for p in copy.deepcopy(self.probes) if p["id"] != probe_id]
                with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
                    checker.validate_probe_manifest(changed)

    def test_all_required_steps_and_directives_protected(self):
        for probe_id in ("L-37", "L-38"):
            for index in range(6):
                with self.subTest(probe=probe_id, index=index):
                    changed = copy.deepcopy(self.probes)
                    next(p for p in changed if p["id"] == probe_id)["calls"].pop(index)
                    with self.assertRaisesRegex(ValueError, "probe " + probe_id):
                        checker.validate_probe_manifest(changed)
                    fields = (("method", "DELETE"), ("path", "/models/unknown"),
                              ("assert", {"status": 200})) if index >= 2 else (
                                  ("method", "DELETE"), ("path", "/models/unknown"))
                    for field, value in fields:
                        changed = copy.deepcopy(self.probes)
                        next(p for p in changed if p["id"] == probe_id)["calls"][index][field] = value
                        with self.assertRaisesRegex(ValueError, "probe " + probe_id):
                            checker.validate_probe_manifest(changed)
                    changed = copy.deepcopy(self.probes)
                    step = next(p for p in changed if p["id"] == probe_id)["calls"][index]
                    if index == 0:
                        step.pop("capture_model" if probe_id == "L-37" else "capture_term")
                    elif index == 1:
                        step["assert"] = {"status": 200}
                    else:
                        step["assert"] = {"status": 200}
                    with self.assertRaisesRegex(ValueError, "probe " + probe_id):
                        checker.validate_probe_manifest(changed)

    def exercise(self, probe_id, wrong_step=None, wrong_status=200):
        original = {}
        seen = []
        def fake_http(_server, method, path, body=None, token=None):
            seen.append((method, path))
            index = len(seen) - 1
            if method == "POST":
                original.update(copy.deepcopy(body))
                return 200, {"result": copy.deepcopy(body)}
            if index == 1:
                return 200, {"result": copy.deepcopy(original)}
            status = wrong_status if index == wrong_step else 400
            return status, {"metadata": {}, "result": {}}
        results = checker.Results()
        with mock.patch.object(checker, "http_call", side_effect=fake_http):
            checker.run_live_probe(
                "http://example.test/genx/v1", self.entries[probe_id],
                {"conformance_dir": str(CONF)}, results, None, None)
        return results.failures, seen

    def test_runner_reads_original_before_all_negative_cases(self):
        for probe_id in ("L-37", "L-38"):
            with self.subTest(probe=probe_id):
                failures, seen = self.exercise(probe_id)
                self.assertEqual(0, failures)
                self.assertEqual(6, len(seen))
                self.assertEqual("POST", seen[0][0])
                self.assertTrue(all(method == "GET" for method, _ in seen[1:]))

    def test_runner_fail_closed_on_each_bad_duplicate_response(self):
        for probe_id in ("L-37", "L-38"):
            for index in range(2, 6):
                for status in (200, 500):
                    with self.subTest(probe=probe_id, index=index, status=status):
                        failures, seen = self.exercise(probe_id, index, status)
                        self.assertEqual(1, failures)
                        self.assertEqual(index + 1, len(seen))


if __name__ == "__main__":
    unittest.main()

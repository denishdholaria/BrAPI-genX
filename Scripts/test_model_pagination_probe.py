#!/usr/bin/env python3
"""Mission 196: fail-closed L-31 probe and full-record slice mutation guards."""
from __future__ import annotations

import copy
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

import yaml
import checkGenXConformance as checker

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "Specification" / "BrAPI-GenX" / "Conformance" / "probes.yaml"


class ModelPaginationProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))["probes"]
        cls.probe = next(p for p in cls.probes if p["id"] == "L-31")

    def test_registered_manifest_is_exact(self):
        self.assertIsNone(checker.validate_probe_manifest(self.probes))
        self.assertEqual(len(checker.MODEL_PAGINATION_PROBE_STEPS),
                         len(self.probe["calls"]))

    def test_probe_or_any_step_cannot_be_removed(self):
        without = [p for p in copy.deepcopy(self.probes) if p["id"] != "L-31"]
        with self.assertRaisesRegex(ValueError, "missing baseline conformance probes"):
            checker.validate_probe_manifest(without)
        for index in range(len(self.probe["calls"])):
            with self.subTest(index=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-31")["calls"].pop(index)
                with self.assertRaisesRegex(ValueError, "probe L-31"):
                    checker.validate_probe_manifest(changed)

    def test_each_path_method_fixture_and_assertion_is_mandatory(self):
        for index in range(len(self.probe["calls"])):
            for field, replacement in (
                ("method", "DELETE"),
                ("path", "/models?mutation=invalid"),
                ("assert", {"status": 200} if index >= 3
                 else {"status": 202}),
            ):
                with self.subTest(index=index, field=field):
                    changed = copy.deepcopy(self.probes)
                    call = next(p for p in changed if p["id"] == "L-31")["calls"][index]
                    call[field] = replacement
                    with self.assertRaises(ValueError):
                        checker.validate_probe_manifest(changed)
        for index in range(3):
            with self.subTest(fixture=index):
                changed = copy.deepcopy(self.probes)
                next(p for p in changed if p["id"] == "L-31")["calls"][index][
                    "body_fixture"] = "live_model_submit"
                with self.assertRaisesRegex(ValueError, "probe L-31"):
                    checker.validate_probe_manifest(changed)

    def originals(self):
        return [
            {"modelDbId": "reference:model:test", "modelVersion": str(index),
             "status": status, "artifactDigest": "d" * 64,
             "modelName": "Model " + str(index)}
            for index, status in enumerate(("active", "deprecated", "active"), 1)
        ]

    def response(self, originals, path, mutate_rows=None, mutate_page=None):
        query = parse_qs(urlsplit(path).query, keep_blank_values=True)
        page = int(query.get("page", ["0"])[0] or "0")
        size = int(query.get("pageSize", ["1000"])[0] or "1000")
        filt = query.get("status", [None])[0]
        matched = [row for row in originals if filt is None or row["status"] == filt]
        rows = copy.deepcopy(matched[page * size:(page + 1) * size])
        metadata = {"currentPage": page, "pageSize": size,
                    "totalCount": len(matched),
                    "totalPages": (len(matched) + size - 1) // size if matched else 0}
        if mutate_rows:
            rows = mutate_rows(rows)
        if mutate_page:
            metadata = mutate_page(metadata)
        return {"result": {"data": rows}, "metadata": {"pagination": metadata}}

    def test_real_rows_and_metadata_are_compared(self):
        original = self.originals()
        paths = [
            "/models?modelDbId=reference:model:test&page=0&pageSize=2",
            "/models?modelDbId=reference:model:test&page=1&pageSize=2",
            "/models?modelDbId=reference:model:test&page=4&pageSize=2",
            "/models?modelDbId=reference:model:test&status=active&page=1&pageSize=1",
            "/models?modelDbId=reference:model:test&status=revoked&page=0&pageSize=2",
            "/models?modelDbId=reference:model:test",
        ]
        for path in paths:
            with self.subTest(path=path):
                valid = self.response(original, path)
                self.assertIsNone(checker.model_pagination_slice_problem(
                    200, valid, original, path))
                for attr in ("currentPage", "pageSize", "totalCount", "totalPages"):
                    mutated = self.response(original, path, mutate_page=lambda meta: {
                        **meta, attr: meta[attr] + 1,
                    })
                    self.assertIsNotNone(checker.model_pagination_slice_problem(
                        200, mutated, original, path))
                self.assertIsNotNone(checker.model_pagination_slice_problem(
                    400, valid, original, path))
        for modify in (
            lambda rows: list(reversed(rows)),
            lambda rows: [rows[0], copy.deepcopy(rows[0])],
            lambda rows: [{**rows[0], "artifactDigest": "0" * 64}, rows[1]],
            lambda rows: rows[:1],
            lambda rows: rows + [copy.deepcopy(original[2])],
        ):
            with self.subTest(change=str(modify)):
                broken = self.response(original, paths[0], mutate_rows=modify)
                self.assertIsNotNone(checker.model_pagination_slice_problem(
                    200, broken, original, paths[0]))
        wrong_type = self.response(original, paths[0], mutate_page=lambda meta: {
            **meta, "pageSize": True,
        })
        self.assertIsNotNone(checker.model_pagination_slice_problem(
            200, wrong_type, original, paths[0]))


if __name__ == "__main__":
    unittest.main()

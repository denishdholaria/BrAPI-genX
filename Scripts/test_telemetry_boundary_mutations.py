#!/usr/bin/env python3
"""Mission 205: falsify altered Telemetry source and aggregation boundaries."""
from __future__ import annotations
import copy
import unittest
from verify_filtered_collection_source_integrity import verify_exact_page
from verify_telemetry_boundary_source_integrity import buckets


class TelemetryBoundaryMutationTests(unittest.TestCase):
    @staticmethod
    def raw():
        return [
            {"deviceDbId": "station-a", "sensorDbId": "sensor-a",
             "timestamp": "2026-09-07T08:00:00Z", "value": 10.0,
             "unit": "degree_celsius", "quality": "good",
             "provenance": {"algorithmVersion": "original"}},
            {"deviceDbId": "station-a", "sensorDbId": "sensor-a",
             "timestamp": "2026-09-07T08:00:30Z", "value": 14.0,
             "unit": "degree_celsius", "quality": "suspect",
             "provenance": {"algorithmVersion": "original"}},
        ]

    @staticmethod
    def response(originals, page=0, size=1000):
        count = len(originals)
        return {"metadata": {"pagination": {
            "currentPage": page, "pageSize": size, "totalCount": count,
            "totalPages": (count + size - 1) // size if count else 0}},
            "result": {"data": copy.deepcopy(
                originals[page * size:(page + 1) * size])}}

    def check_bad(self, originals, mutation, page=0, size=1000):
        result = self.response(originals, page, size)
        mutation(result)
        with self.assertRaises(AssertionError):
            verify_exact_page(result, originals, page, size)

    def test_original_and_empty_boundaries_accepted(self):
        raw = self.raw()
        verify_exact_page(self.response(raw), raw)
        verify_exact_page(self.response([], 0, 2), [], 0, 2)
        verify_exact_page(self.response(raw, 1, 1), raw, 1, 1)

    def test_half_open_source_and_device_sensor_mutations_rejected(self):
        original = self.raw()
        self.check_bad(original, lambda r: r["result"]["data"][0].update(
            timestamp="2026-09-07T08:00:01Z"))
        self.check_bad(original, lambda r: r["result"]["data"][0].update(
            deviceDbId="station-b"))
        self.check_bad(original, lambda r: r["result"]["data"][1].update(
            sensorDbId="other-sensor"))
        self.check_bad(original, lambda r: r["result"]["data"][1].update(
            quality="good"))
        self.check_bad(original, lambda r: r["result"]["data"][1].update(
            value=14.5))
        self.check_bad(original, lambda r: r["result"]["data"][0][
            "provenance"].update(algorithmVersion="invented"))
        self.check_bad(original, lambda r: r["result"]["data"].append(
            {**original[1], "timestamp": "2026-09-07T08:01:00Z"}))
        self.check_bad(original, lambda r: r["result"]["data"].pop(0))

    def test_mean_and_window_partition_corruptions_rejected(self):
        expected = buckets("mean", [
            ("2026-09-07T08:00:00Z", 12.0, 2),
            ("2026-09-07T08:01:00Z", 20.0, 1),
            ("2026-09-07T08:03:00Z", 30.0, 1),
        ])
        verify_exact_page(self.response(expected, 0, 2), expected, 0, 2)
        verify_exact_page(self.response(expected, 1, 2), expected, 1, 2)
        tests = (
            lambda r: r["result"]["data"][0].update(value=12.5),
            lambda r: r["result"]["data"][0].update(sampleCount=1),
            lambda r: r["result"]["data"][1].update(windowStart="2026-09-07T08:02:00Z"),
            lambda r: r["result"]["data"][1].update(aggregation="count"),
            lambda r: r["result"]["data"].reverse(),
            lambda r: r["result"]["data"].append(copy.deepcopy(
                r["result"]["data"][0])),
            lambda r: r["result"]["data"].pop(),
            lambda r: r["metadata"]["pagination"].update(totalCount=2),
            lambda r: r["metadata"]["pagination"].update(totalPages=1),
            lambda r: r["metadata"]["pagination"].update(pageSize=True),
        )
        for index, mutation in enumerate(tests):
            with self.subTest(index=index):
                self.check_bad(expected, mutation, 0, 2)
        self.check_bad(expected, lambda r: r["result"]["data"][0].update(
            sampleCount=False), 1, 2)
        self.check_bad(expected, lambda r: r["result"]["data"].append(
            copy.deepcopy(expected[0])), 1, 2)

    def test_wrong_count_bucket_not_accepted(self):
        expected = buckets("count", [
            ("2026-09-07T08:00:00Z", 3, 3),
            ("2026-09-07T08:02:00Z", 1, 1),
        ])
        self.check_bad(expected, lambda r: r["result"]["data"][0].update(
            value=2))
        self.check_bad(expected, lambda r: r["result"]["data"][0].update(
            sampleCount=2))
        self.check_bad(expected, lambda r: r["result"]["data"].insert(
            1, {"windowStart": "2026-09-07T08:01:00Z",
                "aggregation": "count", "value": 0, "sampleCount": 0}))


if __name__ == "__main__":
    unittest.main()

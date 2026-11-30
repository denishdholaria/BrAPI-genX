#!/usr/bin/env python3
"""Mission 201: Python-only loopback Telemetry scalar-query regression.

Uses the in-memory development reference, not an independently operated
telemetry service, durable store, authorization policy or TypeScript parity.
"""
from __future__ import annotations
import copy
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
import uuid
from genx_test_server import create_server
from checkGenXConformance import DUPLICATE_TELEMETRY_QUERY_PATHS

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "telemetry_batch.json")


class TelemetryQueryReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        suffix = uuid.uuid4().hex[:10]
        cls.device = f"station-query-{suffix}"
        cls.other_device = f"station-other-{suffix}"
        sources = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.records = []
        for point in sources:
            record = copy.deepcopy(point)
            record["deviceDbId"] = cls.device
            cls.records.append(record)
        cls.other_sensor = copy.deepcopy(cls.records[1])
        cls.other_sensor.update(sensorDbId="soil-moisture-01", value=33.0)
        cls.other_record = copy.deepcopy(cls.records[1])
        cls.other_record.update(deviceDbId=cls.other_device, value=88.0)
        status, response = cls.request("POST", "/telemetry", [
            *cls.records, cls.other_sensor, cls.other_record])
        if (status != 200 or response.get("result") != {
                "appended": 5, "replayed": 0, "conflicts": []}):
            raise AssertionError("reference telemetry seeding failed")
        # Timestamp sorting is stable among points sharing a timestamp.
        cls.all_device = [cls.records[0], cls.records[1],
                          cls.other_sensor, cls.records[2]]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    @classmethod
    def request(cls, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = Request(cls.url + path, data=data, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.load(resp)
        except HTTPError as err:
            err.read()
            return err.code, None

    def assert_collection(self, path, expected, page=0, size=1000, count=None):
        status, body = self.request("GET", path)
        self.assertEqual(200, status, path)
        self.assertIsInstance(body, dict)
        self.assertEqual(expected, body["result"]["data"], path)
        count = len(expected) if count is None else count
        self.assertEqual({"currentPage": page, "pageSize": size,
                          "totalCount": count,
                          "totalPages": (count + size - 1) // size if count else 0},
                         body["metadata"]["pagination"], path)

    def test_all_thirty_two_repetitions_rejected(self):
        self.assertEqual(32, len(DUPLICATE_TELEMETRY_QUERY_PATHS))
        for path in DUPLICATE_TELEMETRY_QUERY_PATHS:
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status, path)

    def test_device_sensor_and_time_range_are_precise(self):
        prefix = f"/telemetry?deviceDbId={self.device}"
        self.assert_collection(prefix + "&sensorDbId=air-temp-01", self.records)
        self.assert_collection(f"/telemetry?deviceDbId={self.other_device}",
                               [self.other_record])
        self.assert_collection(prefix + "&sensorDbId=absent", [], count=0)
        self.assert_collection(prefix + "&sensorDbId=air-temp-01"
                               "&from=2026-09-07T08:01:00Z"
                               "&to=2026-09-07T08:02:00Z",
                               [self.records[1]])
        self.assert_collection(prefix + "&sensorDbId=air-temp-01"
                               "&to=2026-09-07T08:00:00Z", [], count=0)

    def test_aggregation_buckets_and_source_points(self):
        base = (f"/telemetry?deviceDbId={self.device}&sensorDbId=air-temp-01"
                "&from=2026-09-07T08:00:00Z&to=2026-09-07T08:03:00Z")
        mean = [
            {"windowStart": p["timestamp"], "aggregation": "mean",
             "value": p["value"], "sampleCount": 1}
            for p in self.records
        ]
        self.assert_collection(base + "&aggregation=mean&windowSeconds=60", mean)
        count = [
            {"windowStart": "2026-09-07T08:00:00Z", "aggregation": "count",
             "value": 2, "sampleCount": 2},
            {"windowStart": "2026-09-07T08:02:00Z", "aggregation": "count",
             "value": 1, "sampleCount": 1},
        ]
        self.assert_collection(base + "&aggregation=count&windowSeconds=120", count)
        self.assert_collection(base + "&aggregation=count&windowSeconds=",
                               [{"windowStart": "2026-09-07T08:00:00Z",
                                 "aggregation": "count", "value": 3,
                                 "sampleCount": 3}])

    def test_single_encoded_empty_and_unknown_query_compatibility(self):
        encoded = (f"/telemetry?device%44bId={self.device}&sensor%44bId=air-temp-01"
                   "&aggreg%61tion=none")
        self.assert_collection(encoded, self.records)
        self.assert_collection(
            f"/telemetry?deviceDbId={self.device}&sensorDbId=&from=&to="
            "&aggregation=&windowSeconds=&page=&pageSize=",
            self.all_device, count=4)
        self.assert_collection(
            f"/telemetry?deviceDbId={self.device}&sensorDbId=air-temp-01"
            "&unused=one&unused=two", self.records, count=3)

    def test_raw_record_pagination_and_metadata(self):
        prefix = f"/telemetry?deviceDbId={self.device}&sensorDbId=air-temp-01"
        self.assert_collection(prefix + "&page=0&pageSize=2",
                               self.records[:2], page=0, size=2, count=3)
        self.assert_collection(prefix + "&page=1&pageSize=2",
                               self.records[2:], page=1, size=2, count=3)
        self.assert_collection(prefix + "&page=2&pageSize=2",
                               [], page=2, size=2, count=3)
        self.assert_collection(prefix + "&page=-1&pageSize=0",
                               [self.records[0]], page=0, size=1, count=3)

    def test_existing_single_parameter_errors_preserved(self):
        prefix = f"/telemetry?deviceDbId={self.device}"
        for query in ("&from=invalid", "&to=invalid", "&windowSeconds=bad",
                      "&windowSeconds=-1", "&aggregation=unknown",
                      "&page=invalid", "&pageSize=1.5"):
            with self.subTest(query=query):
                status, _ = self.request("GET", prefix + query)
                self.assertEqual(400, status)


if __name__ == "__main__":
    unittest.main()

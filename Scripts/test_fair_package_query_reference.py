#!/usr/bin/env python3
"""Mission 199: Python-only loopback FAIR Package collection query regression.

No real embargo service, identity policy, persistent state or TypeScript parity
is represented by this project-owned in-memory reference test.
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
from checkGenXConformance import DUPLICATE_PACKAGE_LIST_QUERY_PATHS

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "package_submit.json")


class FairPackageQueryReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        source = json.loads(FIXTURE.read_text(encoding="utf-8"))
        suffix = uuid.uuid4().hex[:10]
        cls.records = []
        for index, (rights, license_) in enumerate((("open", "CC-BY-4.0"),
                                                    ("restricted", "CC-BY-4.0"),
                                                    ("open", "MIT")), start=1):
            record = copy.deepcopy(source)
            record.update(packageDbId=f"test-authority:package:query-{suffix}-{index}",
                          accessRights=rights, license=license_,
                          title=f"Source-backed FAIR package query {suffix}-{index}")
            cls.records.append(record)
        for record in cls.records:
            status, body = cls.request("POST", "/fair-packages", record)
            if status != 200 or body.get("result") != record:
                raise AssertionError("reference FAIR Package registration failed")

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
            with urlopen(req, timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            exc.read()
            return exc.code, None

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

    def test_all_sixteen_duplicate_queries_rejected(self):
        self.assertEqual(16, len(DUPLICATE_PACKAGE_LIST_QUERY_PATHS))
        for path in DUPLICATE_PACKAGE_LIST_QUERY_PATHS:
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)

    def test_single_filters_and_combination_preserved(self):
        self.assert_collection("/fair-packages?accessRights=open",
                               [self.records[0], self.records[2]])
        self.assert_collection("/fair-packages?license=CC-BY-4.0", self.records[:2])
        self.assert_collection("/fair-packages?accessRights=open&license=CC-BY-4.0",
                               [self.records[0]])
        self.assert_collection("/fair-packages?license=absent", [], count=0)

    def test_single_encoded_empty_and_unknown_keys_preserved(self):
        self.assert_collection("/fair-packages?lic%65nse=MIT", [self.records[2]])
        self.assert_collection("/fair-packages?license=&page=&pageSize=",
                               self.records, count=3)
        self.assert_collection("/fair-packages?unknown=one&unknown=two",
                               self.records, count=3)

    def test_pagination_order_records_and_counts_preserved(self):
        prefix = "/fair-packages?accessRights=open"
        self.assert_collection(prefix + "&page=0&pageSize=1",
                               [self.records[0]], page=0, size=1, count=2)
        self.assert_collection(prefix + "&page=1&pageSize=1",
                               [self.records[2]], page=1, size=1, count=2)
        self.assert_collection(prefix + "&page=2&pageSize=1",
                               [], page=2, size=1, count=2)
        self.assert_collection(prefix + "&page=-1&pageSize=0",
                               [self.records[0]], page=0, size=1, count=2)

    def test_existing_single_numeric_errors_rejected(self):
        for path in ("/fair-packages?page=invalid",
                     "/fair-packages?pageSize=1.5"):
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Mission 198: loopback Python-only Variant Matrix query regression.

The independent TypeScript reference has no Variant Matrix list implementation.
No externally operated service or persistent storage is used.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
import uuid
from genx_test_server import create_server
from checkGenXConformance import DUPLICATE_MATRIX_LIST_QUERY_PATHS

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "matrix_submit.json")


class MatrixQueryReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        source = json.loads(FIXTURE.read_text(encoding="utf-8"))
        suffix = uuid.uuid4().hex[:10]
        cls.records = []
        for index, (variant_set, fmt) in enumerate((("VS_1042", "VCF"),
                                                     ("VS_1042", "BCF"),
                                                     ("VS_9000", "VCF")), 1):
            record = copy.deepcopy(source)
            record.update(matrixDbId=f"test-authority:matrix:query-{suffix}-{index}",
                          variantSetDbId=variant_set, format=fmt,
                          fileURL=f"drs://institute.org/objects/query-{suffix}-{index}",
                          fileDigest=hashlib.sha256(
                              f"matrix-{suffix}-{index}".encode()).hexdigest())
            cls.records.append(record)
        for record in cls.records:
            code, response = cls.request("POST", "/variantmatrices", record)
            if code != 200 or response.get("result") != record:
                raise AssertionError("reference matrix registration failed")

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

    def test_repeated_scalar_keys_all_reject(self):
        self.assertEqual(16, len(DUPLICATE_MATRIX_LIST_QUERY_PATHS))
        for path in DUPLICATE_MATRIX_LIST_QUERY_PATHS:
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)

    def test_single_filters_and_conjunction_preserved(self):
        self.assert_collection("/variantmatrices?variantSetDbId=VS_1042", self.records[:2])
        self.assert_collection("/variantmatrices?format=VCF",
                               [self.records[0], self.records[2]])
        self.assert_collection("/variantmatrices?variantSetDbId=VS_1042&format=VCF",
                               [self.records[0]])
        self.assert_collection("/variantmatrices?variantSetDbId=missing", [], count=0)

    def test_encoded_single_blank_and_unknown_queries_preserved(self):
        self.assert_collection("/variantmatrices?variantSet%44bId=VS_9000",
                               [self.records[2]])
        self.assert_collection("/variantmatrices?format=&page=&pageSize=",
                               self.records, count=3)
        self.assert_collection("/variantmatrices?unused=a&unused=b",
                               self.records, count=3)

    def test_paginated_source_records_and_counters_preserved(self):
        prefix = "/variantmatrices?variantSetDbId=VS_1042"
        self.assert_collection(prefix + "&page=0&pageSize=1",
                               [self.records[0]], page=0, size=1, count=2)
        self.assert_collection(prefix + "&page=1&pageSize=1",
                               [self.records[1]], page=1, size=1, count=2)
        self.assert_collection(prefix + "&page=2&pageSize=1",
                               [], page=2, size=1, count=2)
        self.assert_collection(prefix + "&page=-1&pageSize=0",
                               [self.records[0]], page=0, size=1, count=2)

    def test_existing_single_numeric_errors_rejected(self):
        for path in ("/variantmatrices?page=invalid",
                     "/variantmatrices?pageSize=1.5"):
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Mission 203: bounded pagination on all five Python-only collections.

Controlled in-memory loopback reference only. No TypeScript parity, external
service, secure tenancy, persistence, or large-dataset benchmark is claimed.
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
from genx_test_server import create_server, MAX_SAFE_JOB_PAGE_INTEGER

CONF = Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" / "Conformance" / "fixtures"
MAX = MAX_SAFE_JOB_PAGE_INTEGER


class PythonCollectionBoundedPaginationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        suffix = uuid.uuid4().hex[:10]
        cls.id = suffix
        cls.lot = f"LOT-203-{suffix}"
        device = f"station-203-{suffix}"
        cls.collections = {}
        specs = (
            ("term", "term_submit.json", "/variable-terms", "variableDbId",
             f"test-authority:variable:page-{suffix}"),
            ("matrix", "matrix_submit.json", "/variantmatrices", "matrixDbId",
             f"test-authority:matrix:page-{suffix}"),
            ("package", "package_submit.json", "/fair-packages", "packageDbId",
             f"test-authority:package:page-{suffix}"),
        )
        for kind, fixture, endpoint, field, identifier in specs:
            original = json.loads((CONF / fixture).read_text(encoding="utf-8"))
            records = []
            for index in (1, 2):
                body = copy.deepcopy(original)
                body[field] = identifier if kind == "term" else f"{identifier}-{index}"
                if kind == "term":
                    body["version"] = str(index)
                elif kind == "matrix":
                    body["fileURL"] = f"drs://institute.org/query-{suffix}-{index}"
                else:
                    body["title"] = f"Bounded package {suffix}-{index}"
                code, result = cls.request("POST", endpoint, body)
                if code != 200 or result.get("result") != body:
                    raise AssertionError(f"{kind} source publication failed")
                records.append(body)
            query = f"?variableDbId={identifier}" if kind == "term" else (
                "?variantSetDbId=VS_1042" if kind == "matrix" else "?accessRights=open")
            cls.collections[kind] = (endpoint + query, records)
        ledger_source = json.loads((CONF / "ledger_submit.json").read_text(encoding="utf-8"))
        ledger = []
        for index in (1, 2):
            body = copy.deepcopy(ledger_source)
            body.update(quantity=f"{index}.000", idempotencyKey=str(uuid.uuid4()))
            code, result = cls.request("POST", f"/seedlots/{cls.lot}/ledger", body)
            if code != 200 or not isinstance(result.get("result"), dict):
                raise AssertionError("ledger publication failed")
            item = result["result"]
            if item.get("position") != index - 1 or any(item.get(k) != v for k,v in body.items()):
                raise AssertionError("ledger identity or source fields changed")
            ledger.append(item)
        cls.collections["ledger"] = (f"/seedlots/{cls.lot}/ledger?entryType=move", ledger)
        telemetry = json.loads((CONF / "telemetry_batch.json").read_text(encoding="utf-8"))
        for point in telemetry:
            point["deviceDbId"] = device
        code, result = cls.request("POST", "/telemetry", telemetry)
        if code != 200 or result.get("result") != {
                "appended": 3, "replayed": 0, "conflicts": []}:
            raise AssertionError("telemetry publication failed")
        cls.collections["telemetry"] = (
            f"/telemetry?deviceDbId={device}&sensorDbId=air-temp-01&aggregation=none",
            telemetry)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    @classmethod
    def request(cls, method, path, body=None):
        req = Request(cls.url + path,
                      data=json.dumps(body).encode("utf-8") if body is not None else None,
                      method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            exc.read()
            return exc.code, None

    def assert_collection(self, path, rows, page, size, count):
        code, result = self.request("GET", path)
        self.assertEqual(200, code, path)
        self.assertIsInstance(result, dict)
        self.assertEqual(rows, result["result"]["data"], path)
        pagination = result["metadata"]["pagination"]
        self.assertEqual({"currentPage": page, "pageSize": size,
                          "totalCount": count,
                          "totalPages": (count + size - 1) // size if count else 0},
                         pagination, path)
        for value in pagination.values():
            self.assertIs(type(value), int, path)
            self.assertLessEqual(value, MAX, path)

    def test_bounded_large_safe_coordinates_retain_exact_source(self):
        for kind, (prefix, originals) in self.collections.items():
            with self.subTest(kind=kind):
                separator = "&" if "?" in prefix else "?"
                self.assert_collection(prefix + separator + f"page=0&pageSize={MAX}",
                                       originals, 0, MAX, len(originals))
                self.assert_collection(prefix + separator +
                                       "page=4503599627370494&pageSize=2",
                                       [], 4503599627370494, 2, len(originals))
                self.assert_collection(prefix + separator +
                                       f"page={MAX - 1}&pageSize=1",
                                       [], MAX - 1, 1, len(originals))

    def test_legacy_defaults_clamp_encoded_keys_and_page_slices(self):
        for kind, (prefix, originals) in self.collections.items():
            sep = "&" if "?" in prefix else "?"
            with self.subTest(kind=kind):
                self.assert_collection(prefix + sep + "page=&pageSize=",
                                       originals, 0, 1000, len(originals))
                self.assert_collection(prefix + sep + "page=-1&pageSize=0",
                                       originals[:1], 0, 1, len(originals))
                self.assert_collection(prefix + sep + "%70age=1&page%53ize=1",
                                       originals[1:2], 1, 1, len(originals))
                self.assert_collection(prefix + sep + "unused=one&unused=two",
                                       originals, 0, 1000, len(originals))

    def test_malformed_precision_and_overflow_all_rejected(self):
        invalid = ("page=invalid", "page=1.5", "page=1e3", "page=1_0",
                   "page=%D9%A1", "pageSize=invalid", "pageSize=1.5",
                   "pageSize=1e3", "pageSize=1_0", "pageSize=%D9%A1",
                   f"page={MAX+1}", f"pageSize={MAX+1}",
                   "page=18446744073709551616",
                   "pageSize=18446744073709551616",
                   f"page={MAX}&pageSize=1",
                   "page=4503599627370495&pageSize=2",
                   f"page=1&pageSize={MAX}")
        for kind, (prefix, _) in self.collections.items():
            sep = "&" if "?" in prefix else "?"
            for params in invalid:
                with self.subTest(kind=kind, params=params):
                    code, _ = self.request("GET", prefix + sep + params)
                    self.assertEqual(400, code, prefix + sep + params)


if __name__ == "__main__":
    unittest.main()

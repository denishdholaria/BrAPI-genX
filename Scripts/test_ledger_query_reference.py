#!/usr/bin/env python3
"""Mission 200: Python-only loopback Seed-Lot Ledger collection query regression.

Tests an experimental, per-process in-memory reference, not a persistent
multi-lot transfer service, external authorization, or TypeScript parity.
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
from checkGenXConformance import DUPLICATE_LEDGER_LIST_QUERY_PATHS

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "ledger_submit.json")


class LedgerQueryReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        suffix = uuid.uuid4().hex[:10]
        cls.lot = f"LOT-200-{suffix}"
        cls.other = f"LOT-OTHER-{suffix}"
        source = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.entries = []
        for number, (entry_type, quantity) in enumerate(
                (("move", "1.000"), ("adjust", "2.000"), ("move", "3.000")), 1):
            doc = copy.deepcopy(source)
            doc.update(entryType=entry_type, quantity=quantity,
                       idempotencyKey=str(uuid.uuid4()))
            status, body = cls.request("POST", f"/seedlots/{cls.lot}/ledger", doc)
            if status != 200 or not isinstance(body, dict):
                raise AssertionError("failed to publish test ledger entry")
            entry = body.get("result")
            if (not isinstance(entry, dict) or entry.get("seedLotDbId") != cls.lot
                    or entry.get("position") != number - 1
                    or any(entry.get(k) != v for k, v in doc.items())):
                raise AssertionError("source ledger fields or positions changed on append")
            cls.entries.append(entry)
        other_doc = copy.deepcopy(source)
        other_doc.update(entryType="move", quantity="9.000",
                         idempotencyKey=str(uuid.uuid4()))
        status, body = cls.request("POST", f"/seedlots/{cls.other}/ledger", other_doc)
        if status != 200:
            raise AssertionError("failed to seed unrelated lot")
        cls.other_entry = body["result"]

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
        status, response = self.request("GET", path)
        self.assertEqual(200, status, path)
        self.assertIsInstance(response, dict)
        self.assertEqual(expected, response["result"]["data"], path)
        count = len(expected) if count is None else count
        self.assertEqual({"currentPage": page, "pageSize": size,
                          "totalCount": count,
                          "totalPages": (count + size - 1) // size if count else 0},
                         response["metadata"]["pagination"], path)

    def test_all_twelve_duplicate_queries_rejected(self):
        self.assertEqual(12, len(DUPLICATE_LEDGER_LIST_QUERY_PATHS))
        for path in DUPLICATE_LEDGER_LIST_QUERY_PATHS:
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)

    def test_single_filter_and_source_identity_per_lot(self):
        prefix = f"/seedlots/{self.lot}/ledger"
        self.assert_collection(prefix, self.entries)
        self.assert_collection(prefix + "?entryType=move",
                               [self.entries[0], self.entries[2]])
        self.assert_collection(prefix + "?entryType=adjust", [self.entries[1]])
        self.assert_collection(prefix + "?entryType=trade", [], count=0)
        self.assert_collection(f"/seedlots/{self.other}/ledger",
                               [self.other_entry])
        self.assert_collection("/seedlots/LOT-NONEXISTENT/ledger", [], count=0)

    def test_single_encoded_blank_and_unknown_keys_preserved(self):
        prefix = f"/seedlots/{self.lot}/ledger"
        self.assert_collection(prefix + "?entry%54ype=adjust", [self.entries[1]])
        self.assert_collection(prefix + "?entryType=&page=&pageSize=",
                               self.entries, count=3)
        self.assert_collection(prefix + "?unknown=one&unknown=two",
                               self.entries, count=3)

    def test_filter_before_slicing_and_positions_stable(self):
        prefix = f"/seedlots/{self.lot}/ledger?entryType=move"
        self.assert_collection(prefix + "&page=0&pageSize=1",
                               [self.entries[0]], page=0, size=1, count=2)
        self.assert_collection(prefix + "&page=1&pageSize=1",
                               [self.entries[2]], page=1, size=1, count=2)
        self.assert_collection(prefix + "&page=2&pageSize=1",
                               [], page=2, size=1, count=2)
        self.assert_collection(prefix + "&page=-1&pageSize=0",
                               [self.entries[0]], page=0, size=1, count=2)

    def test_existing_single_numeric_errors_rejected(self):
        prefix = f"/seedlots/{self.lot}/ledger"
        for query in ("?page=invalid", "?pageSize=1.5"):
            with self.subTest(query=query):
                status, _ = self.request("GET", prefix + query)
                self.assertEqual(400, status)


if __name__ == "__main__":
    unittest.main()

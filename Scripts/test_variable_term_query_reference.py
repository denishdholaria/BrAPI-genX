#!/usr/bin/env python3
"""Mission 197: local Python-only Variable Terms collection query regression.

Creates a temporary project-owned in-memory reference server on loopback.
No production/external endpoints, persistent database, or TypeScript parity.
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
from checkGenXConformance import DUPLICATE_VARIABLE_TERM_QUERY_PATHS

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = (ROOT / "Specification" / "BrAPI-GenX" / "Conformance" /
           "fixtures" / "term_submit.json")


class VariableTermQueryReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        original = json.loads(FIXTURE.read_text(encoding="utf-8"))
        suffix = uuid.uuid4().hex[:10]
        cls.term_id = f"test-authority:variable:repeat-{suffix}"
        cls.other_id = f"test-authority:variable:unrelated-{suffix}"
        cls.terms = []
        for version, status, ontology in (
                ("1", "active", "CO_334"),
                ("2", "deprecated", "CO_999")):
            doc = copy.deepcopy(original)
            doc.update(variableDbId=cls.term_id, version=version,
                       status=status, ontologyDbId=ontology)
            cls.terms.append(doc)
        other = copy.deepcopy(original)
        other.update(variableDbId=cls.other_id, version="1",
                     status="active", ontologyDbId="CO_334")
        cls.terms.append(other)
        for doc in cls.terms:
            code, payload = cls.request("POST", "/variable-terms", doc)
            if code != 200 or payload.get("result") != doc:
                raise AssertionError("reference variable-term publication failed")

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

    def assert_collection(self, path, records, page=0, size=1000, count=None):
        code, response = self.request("GET", path)
        self.assertEqual(200, code, path)
        self.assertIsInstance(response, dict)
        self.assertEqual(records, response["result"]["data"])
        paging = response["metadata"]["pagination"]
        if count is None:
            count = len(records)
        self.assertEqual({
            "currentPage": page,
            "pageSize": size,
            "totalCount": count,
            "totalPages": (count + size - 1) // size if count else 0,
        }, paging)

    def test_all_twenty_repeated_keys_rejected(self):
        self.assertEqual(20, len(DUPLICATE_VARIABLE_TERM_QUERY_PATHS))
        for path in DUPLICATE_VARIABLE_TERM_QUERY_PATHS:
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status, path)

    def test_valid_filters_still_and_combine(self):
        self.assert_collection(
            f"/variable-terms?variableDbId={self.term_id}",
            self.terms[:2])
        self.assert_collection(
            f"/variable-terms?variableDbId={self.term_id}&status=deprecated",
            [self.terms[1]])
        self.assert_collection(
            f"/variable-terms?variableDbId={self.term_id}&ontologyDbId=CO_334&status=active",
            [self.terms[0]])
        self.assert_collection(
            "/variable-terms?ontologyDbId=CO_999", [self.terms[1]])
        self.assert_collection(
            f"/variable-terms?variableDbId={self.term_id}&status=missing",
            [], count=0)

    def test_single_values_percent_aliases_and_empty_preserved(self):
        self.assert_collection(
            f"/variable-terms?variableDbId={self.term_id}&%73tatus=deprecated",
            [self.terms[1]])
        self.assert_collection(
            "/variable-terms?status=&page=&pageSize=",
            self.terms, count=3)
        self.assert_collection(
            "/variable-terms?unused=one&unused=two",
            self.terms, count=3)

    def test_pagination_is_still_applied_after_filters(self):
        path = f"/variable-terms?variableDbId={self.term_id}"
        self.assert_collection(
            path + "&page=0&pageSize=1",
            [self.terms[0]], page=0, size=1, count=2)
        self.assert_collection(
            path + "&page=1&pageSize=1",
            [self.terms[1]], page=1, size=1, count=2)
        self.assert_collection(
            path + "&page=2&pageSize=1",
            [], page=2, size=1, count=2)
        self.assert_collection(
            path + "&page=-1&pageSize=0",
            [self.terms[0]], page=0, size=1, count=2)

    def test_existing_single_numeric_errors_remain_rejected(self):
        for path in ("/variable-terms?page=invalid",
                     "/variable-terms?pageSize=1.5"):
            with self.subTest(path=path):
                status, _ = self.request("GET", path)
                self.assertEqual(400, status)


if __name__ == "__main__":
    unittest.main()

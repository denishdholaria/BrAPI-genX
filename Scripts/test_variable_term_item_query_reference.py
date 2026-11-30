#!/usr/bin/env python3
"""Mission 202: original Variable Term version readback on Python reference."""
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

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "term_submit.json")


class VariableTermVersionReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"
        suffix = uuid.uuid4().hex[:10]
        cls.term_id = f"test-authority:variable:item-{suffix}"
        source = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.originals = []
        for version, status in (("1", "active"), ("2", "deprecated")):
            term = copy.deepcopy(source)
            term.update(variableDbId=cls.term_id, version=version, status=status)
            cls.originals.append(term)
        for original in cls.originals:
            code, body = cls.request("POST", "/variable-terms", original)
            if code != 200 or body.get("result") != original:
                raise AssertionError("term version publication failed")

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

    def assert_version(self, suffix, wanted):
        status, body = self.request("GET", f"/variable-terms/{self.term_id}" + suffix)
        self.assertEqual(200, status, suffix)
        self.assertEqual(wanted, body["result"], suffix)

    def test_exact_latest_blank_and_encoded_originals(self):
        self.assert_version("?version=1", self.originals[0])
        self.assert_version("?version=2", self.originals[1])
        self.assert_version("", self.originals[1])
        self.assert_version("?version=", self.originals[1])
        self.assert_version("?%76ersion=1", self.originals[0])
        self.assert_version("?unknown=first&unknown=second", self.originals[1])

    def test_all_four_duplicates_rejected(self):
        for query in ("?version=1&version=2", "?version=1&version=1",
                      "?version=&version=1", "?version=1&%76ersion=2"):
            with self.subTest(query=query):
                code, _ = self.request("GET", f"/variable-terms/{self.term_id}" + query)
                self.assertEqual(400, code)

    def test_missing_version_and_term_remain_not_found(self):
        code, _ = self.request("GET", f"/variable-terms/{self.term_id}?version=missing")
        self.assertEqual(404, code)
        code, _ = self.request("GET", "/variable-terms/no-such-term")
        self.assertEqual(404, code)


if __name__ == "__main__":
    unittest.main()

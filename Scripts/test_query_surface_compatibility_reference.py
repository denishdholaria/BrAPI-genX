#!/usr/bin/env python3
"""Mission 206: consolidated recognized/unknown query compatibility audit.

Runs local project-owned Python reference. Test scope includes all collection
routes and both item-version selectors, without claiming absent TypeScript
implementations or external implementation parity.
"""
from __future__ import annotations
import json
import threading
from urllib.error import HTTPError
from urllib.request import urlopen
import unittest
from genx_test_server import create_server

class QuerySurfaceCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, init_from_env=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/genx/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    @classmethod
    def get(cls, path):
        try:
            with urlopen(cls.base + path, timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as err:
            err.read()
            return err.code, None

    def test_all_collections_preserve_unknown_and_detect_recognized_aliases(self):
        cases = (
            ("/jobs", "jobType", "analysis", "germplasm_search"),
            ("/models", "modelDbId", "test-authority:model:a",
             "test-authority:model:b"),
            ("/variable-terms", "ontologyDbId", "CO_334", "CO_999"),
            ("/variantmatrices", "format", "VCF", "BCF"),
            ("/fair-packages", "accessRights", "open", "restricted"),
            ("/seedlots/LOT-206/ledger", "entryType", "move", "adjust"),
            ("/telemetry?deviceDbId=station-206", "sensorDbId",
             "air-temp-01", "soil-moisture-01"),
        )
        for base, key, first, second in cases:
            sep = "&" if "?" in base else "?"
            with self.subTest(surface=base):
                ok, data = self.get(base + sep + "unrecognized=a&unrecognized=b")
                self.assertEqual(200, ok)
                self.assertIsInstance(data.get("result", {}).get("data"), list)
                for q in (f"{key}={first}&{key}={second}",
                          f"{key}={first}&{key}={first}",
                          f"{key}=&{key}={first}"):
                    bad, _ = self.get(base + sep + q)
                    self.assertEqual(400, bad, q)
                bad, _ = self.get(base + sep +
                                  f"{key}={first}&%{ord(key[0]):02X}{key[1:]}={second}")
                self.assertEqual(400, bad)

    def test_two_item_version_routes_are_fail_closed(self):
        for base in ("/models/absent-model", "/variable-terms/absent-term"):
            with self.subTest(item=base):
                code, _ = self.get(base + "?version=1")
                self.assertEqual(404, code)
                code, _ = self.get(base + "?unrecognized=a&unrecognized=b")
                self.assertEqual(404, code)
                for query in ("?version=1&version=2",
                              "?version=1&version=1",
                              "?version=&%76ersion=1"):
                    code, _ = self.get(base + query)
                    self.assertEqual(400, code)

    def test_jobs_remain_strict_while_experimental_collections_clamp(self):
        for path in ("/jobs?page=-1", "/jobs?pageSize=0", "/jobs?page=",
                     "/jobs?status=", "/jobs?page=1_0", "/jobs?page=%D9%A1"):
            with self.subTest(path=path):
                code, _ = self.get(path)
                self.assertEqual(400, code)
        for base in ("/models", "/variable-terms", "/variantmatrices",
                     "/fair-packages", "/seedlots/LOT-206/ledger",
                     "/telemetry?deviceDbId=station-206"):
            sep = "&" if "?" in base else "?"
            for query in ("page=-1&pageSize=0",
                          "page=&pageSize=",
                          "page=-9007199254740992&pageSize=1",
                          "pageSize=-9007199254740992"):
                with self.subTest(base=base, query=query):
                    code, data = self.get(base + sep + query)
                    self.assertEqual(200, code)
                    self.assertIsInstance(data.get("metadata", {}).get("pagination"), dict)
            for query in ("page=1_0", "page=%D9%A1",
                          "page=9007199254740992", "pageSize=1e3"):
                with self.subTest(base=base, query=query):
                    code, _ = self.get(base + sep + query)
                    self.assertEqual(400, code)

if __name__ == "__main__":
    unittest.main()

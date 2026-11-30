#!/usr/bin/env python3
"""Mission 195: run the same mandatory Models duplicate cases on both references.

Test only the project-owned in-memory Python and TypeScript servers.
Do not prescribe missing positive pagination behavior in the independent
TypeScript model-list reference; this is a separately tracked limitation.
"""
from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError
from urllib.request import urlopen

from checkGenXConformance import DUPLICATE_MODEL_LIST_QUERY_PATHS

# Positive singular filters and decoded parameter names remain supported.
VALID = (
    ("/models?status=active", "status", "active"),
    ("/models?modelDbId=reference:model:nonexistent", "modelDbId",
     "reference:model:nonexistent"),
    ("/models?%73tatus=active", "status", "active"),
    ("/models?status=active&modelDbId=reference:model:nonexistent",
     "modelDbId", "reference:model:nonexistent"),
    ("/models?page=0", None, None),
    ("/models?pageSize=1", None, None),
)


def query(server, path):
    try:
        with urlopen(server.rstrip("/") + path, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        exc.read()
        return exc.code, None


def verify_valid(server, path, key, expected):
    status, body = query(server, path)
    if status != 200 or not isinstance(body, dict):
        raise AssertionError(f"{server} {path}: expected HTTP 200, got {status}")
    metadata, result = body.get("metadata"), body.get("result")
    paging = metadata.get("pagination") if isinstance(metadata, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    if not isinstance(paging, dict) or not isinstance(rows, list):
        raise AssertionError(f"{server} {path}: malformed Models collection")
    for row in rows:
        if not isinstance(row, dict) or not row.get("modelDbId"):
            raise AssertionError(f"{server} {path}: malformed model artifact")
        if key and row.get(key) != expected:
            raise AssertionError(f"{server} {path}: filtered result not respected")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True, help="project Python reference")
    parser.add_argument("--b", required=True, help="project TypeScript reference")
    args = parser.parse_args()
    for server in (args.a, args.b):
        for path in DUPLICATE_MODEL_LIST_QUERY_PATHS:
            status, _ = query(server, path)
            if status != 400:
                raise AssertionError(
                    f"{server} {path}: expected HTTP 400, got {status}")
        for path, key, expected in VALID:
            verify_valid(server, path, key, expected)
    print(
        f"PASS: {len(DUPLICATE_MODEL_LIST_QUERY_PATHS)} duplicate Models query "
        f"rejections and {len(VALID)} single-value controls in both references")


if __name__ == "__main__":
    main()

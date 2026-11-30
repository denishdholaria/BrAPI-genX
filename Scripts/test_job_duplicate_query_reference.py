#!/usr/bin/env python3
"""Mission 194: bounded duplicate query tests on both project-owned runtimes."""
from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError
from urllib.request import urlopen

from checkGenXConformance import DUPLICATE_JOB_LIST_QUERY_PATHS

VALID_CASES = (
    "/jobs?page=0&pageSize=1",
    "/jobs?status=EXPIRED",
    "/jobs?jobType=germplasm_search&status=EXPIRED",
    "/jobs?%70age=0&pageSize=1",
    "/jobs?jobType=&status=EXPIRED",
)


def query(server, path):
    try:
        with urlopen(server.rstrip("/") + path, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        exc.read()
        return exc.code, None


def verify_valid(server, path):
    status, body = query(server, path)
    if status != 200 or not isinstance(body, dict):
        raise AssertionError(f"{server} {path}: expected HTTP 200, got {status}")
    metadata = body.get("metadata")
    result = body.get("result")
    pagination = metadata.get("pagination") if isinstance(metadata, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    if not isinstance(pagination, dict) or not isinstance(rows, list):
        raise AssertionError(f"{server} {path}: malformed Jobs collection")
    for row in rows:
        if not isinstance(row, dict) or not row.get("jobDbId"):
            raise AssertionError(f"{server} {path}: malformed Job record")
        if row.get("status") == "EXPIRED" and row.get("result") is not None:
            raise AssertionError(f"{server} {path}: expired Job result leaked")
    if "status=EXPIRED" in path:
        if [row.get("jobDbId") for row in rows] != ["JOB_EXPIRED"]:
            raise AssertionError(f"{server} {path}: expired Jobs filter changed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True, help="project Python reference")
    parser.add_argument("--b", required=True, help="project TypeScript reference")
    args = parser.parse_args()
    for server in (args.a, args.b):
        for path in DUPLICATE_JOB_LIST_QUERY_PATHS:
            status, _ = query(server, path)
            if status != 400:
                raise AssertionError(
                    f"{server} {path}: expected HTTP 400, got {status}")
        for path in VALID_CASES:
            verify_valid(server, path)
    print(
        f"PASS: {len(DUPLICATE_JOB_LIST_QUERY_PATHS)} duplicate rejections "
        f"and {len(VALID_CASES)} valid controls in both Jobs references")


if __name__ == "__main__":
    main()

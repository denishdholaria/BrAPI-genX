#!/usr/bin/env python3
"""Mission 193: bounded cross-runtime Jobs pagination precision on test servers.

These very large *valid* pagination requests are intentionally restricted to
project-owned, in-memory Python/TypeScript reference servers, not the public
live conformance probe. Only invalid overflows are registered in L-29.
"""
from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

MAX_SAFE = (1 << 53) - 1

# Exact, safe page arithmetic in the project-owned reference implementations.
VALID_CASES = (
    (f"/jobs?page=0&pageSize={MAX_SAFE}", 0, MAX_SAFE),
    (f"/jobs?page=0&pageSize={MAX_SAFE - 1}", 0, MAX_SAFE - 1),
    (f"/jobs?page={MAX_SAFE - 1}&pageSize=1", MAX_SAFE - 1, 1),
    (f"/jobs?page={(MAX_SAFE - 3) // 2}&pageSize=2",
     (MAX_SAFE - 3) // 2, 2),
)
# Inputs either exceed exact integer precision or exceed it after computing
# the exclusive end of the requested slice.
INVALID_CASES = (
    f"/jobs?page={MAX_SAFE + 1}&pageSize=1",
    f"/jobs?page=0&pageSize={MAX_SAFE + 1}",
    f"/jobs?page={MAX_SAFE}&pageSize=1",
    f"/jobs?page={(MAX_SAFE - 1) // 2}&pageSize=2",
    f"/jobs?page=1&pageSize={MAX_SAFE}",
    f"/jobs?page=2&pageSize={MAX_SAFE}",
    "/jobs?page=18446744073709551616",
    "/jobs?pageSize=18446744073709551616",
)


def query(server, path):
    try:
        with urlopen(server.rstrip("/") + path, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        exc.read()
        return exc.code, None


def verify_valid(server, path, index, size):
    status, body = query(server, path)
    if status != 200 or not isinstance(body, dict):
        raise AssertionError(f"{server} {path}: expected a 200 Jobs envelope, got {status}")
    metadata = body.get("metadata")
    page = metadata.get("pagination") if isinstance(metadata, dict) else None
    result = body.get("result")
    rows = result.get("data") if isinstance(result, dict) else None
    if (not isinstance(page, dict) or not isinstance(rows, list)
            or any(type(page.get(field)) is not int for field in (
                "totalCount", "pageSize", "totalPages", "currentPage"))):
        raise AssertionError(f"{server} {path}: malformed numeric metadata")
    total = page["totalCount"]
    if (page["currentPage"] != index or page["pageSize"] != size
            or total < 1 or page["totalPages"] != max(1, (total + size - 1) // size)
            or len(rows) != min(size, max(0, total - index * size))):
        raise AssertionError(f"{server} {path}: numeric echo, count or slice mismatch")
    if index == 0 and not any(row.get("jobDbId") == "JOB_EXPIRED"
                              for row in rows if isinstance(row, dict)):
        raise AssertionError(f"{server} {path}: seeded expired Job not discoverable")
    for row in rows:
        if (not isinstance(row, dict)
                or not isinstance(row.get("jobDbId"), str)
                or not row["jobDbId"]
                or (row.get("status") == "EXPIRED"
                    and row.get("result") is not None)):
            raise AssertionError(f"{server} {path}: malformed or exposed Job")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True, help="project Python reference")
    parser.add_argument("--b", required=True, help="project TypeScript reference")
    args = parser.parse_args()
    for server in (args.a, args.b):
        for path, index, size in VALID_CASES:
            verify_valid(server, path, index, size)
        for path in INVALID_CASES:
            status, _ = query(server, path)
            if status != 400:
                raise AssertionError(
                    f"{server} {path}: expected HTTP 400, got {status}")
    print(f"PASS: {len(VALID_CASES)} exact and {len(INVALID_CASES)} invalid "
          "Jobs pagination cases against both project reference runtimes")


if __name__ == "__main__":
    main()

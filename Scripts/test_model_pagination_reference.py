#!/usr/bin/env python3
"""Mission 196: exact Model Registry pagination on controlled reference runtimes.

Near-boundary positive requests are intentionally NEVER sent to external servers.
"""
from __future__ import annotations

import argparse
import json
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen

MAX_SAFE = (1 << 53) - 1
DIGEST = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def request(server, method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(server.rstrip("/") + path, data=data, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urlopen(req, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        exc.read()
        return exc.code, None


def verify(server, path, wanted, current_page, page_size, count):
    code, doc = request(server, "GET", path)
    if code != 200 or not isinstance(doc, dict):
        raise AssertionError(f"{server} {path}: HTTP 200 required, got {code}")
    metadata, result = doc.get("metadata"), doc.get("result")
    paging = metadata.get("pagination") if isinstance(metadata, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    if (not isinstance(rows, list) or not isinstance(paging, dict)
            or any(type(paging.get(name)) is not int
                   for name in ("currentPage", "pageSize", "totalCount", "totalPages"))):
        raise AssertionError(f"{server} {path}: malformed model pagination")
    total_pages = (count + page_size - 1) // page_size if count else 0
    if (paging["currentPage"], paging["pageSize"],
            paging["totalCount"], paging["totalPages"]) != (
            current_page, page_size, count, total_pages):
        raise AssertionError(f"{server} {path}: wrong metadata {paging!r}")
    if rows != wanted:
        raise AssertionError(f"{server} {path}: returned wrong full model records")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True, help="project-owned Python reference")
    parser.add_argument("--b", required=True, help="project-owned TypeScript reference")
    args = parser.parse_args()
    model_id = "test-authority:model:pages-" + uuid.uuid4().hex[:12]
    other_id = "test-authority:model:unrelated-" + uuid.uuid4().hex[:12]
    originals = [
        {"modelDbId": model_id, "modelName": f"Pagination model {index}",
         "modelVersion": str(index), "artifactDigest": DIGEST, "status": status}
        for index, status in enumerate(("active", "deprecated", "active"), 1)
    ]
    unrelated = {"modelDbId": other_id, "modelName": "Unrelated model",
                 "modelVersion": "1", "artifactDigest": DIGEST,
                 "status": "active"}
    controls = (
        (f"/models?modelDbId={model_id}&page=0&pageSize=2",
         originals[:2], 0, 2, 3),
        (f"/models?modelDbId={model_id}&page=1&pageSize=2",
         originals[2:], 1, 2, 3),
        (f"/models?modelDbId={model_id}&page=2&pageSize=2",
         [], 2, 2, 3),
        (f"/models?modelDbId={model_id}&page=7&pageSize=2",
         [], 7, 2, 3),
        (f"/models?modelDbId={model_id}", originals, 0, 1000, 3),
        (f"/models?modelDbId={model_id}&page=&pageSize=",
         originals, 0, 1000, 3),
        (f"/models?modelDbId={model_id}&%70age=1&pageSize=1",
         originals[1:2], 1, 1, 3),
        (f"/models?modelDbId={model_id}&page=-1&pageSize=0",
         originals[:1], 0, 1, 3),
        (f"/models?modelDbId={model_id}&status=active&page=1&pageSize=1",
         originals[2:], 1, 1, 2),
        (f"/models?modelDbId={model_id}&status=revoked&page=0&pageSize=2",
         [], 0, 2, 0),
        (f"/models?modelDbId={other_id}&status=revoked",
         [], 0, 1000, 0),
        (f"/models?modelDbId={model_id}&page=0&pageSize={MAX_SAFE}",
         originals, 0, MAX_SAFE, 3),
        (f"/models?modelDbId={model_id}&page={(MAX_SAFE - 3) // 2}&pageSize=2",
         [], (MAX_SAFE - 3) // 2, 2, 3),
        (f"/models?modelDbId={model_id}&page=-9007199254740992&pageSize=2",
         originals[:2], 0, 2, 3),
        (f"/models?modelDbId={model_id}&page=-18446744073709551616&pageSize=2",
         originals[:2], 0, 2, 3),
        (f"/models?modelDbId={model_id}&pageSize=-9007199254740992",
         originals[:1], 0, 1, 3),
        (f"/models?modelDbId={model_id}&pageSize=-18446744073709551616",
         originals[:1], 0, 1, 3),
        (f"/models?modelDbId={model_id}&page=%20%2B0%20&pageSize=%2B2",
         originals[:2], 0, 2, 3),
        (f"/models?modelDbId={model_id}&page=0&pageSize=2&unused=a&unused=b",
         originals[:2], 0, 2, 3),
    )
    invalid = (
        f"/models?modelDbId={model_id}&page=invalid",
        f"/models?modelDbId={model_id}&pageSize=1.5",
        f"/models?modelDbId={model_id}&page={MAX_SAFE}&pageSize=1",
        f"/models?modelDbId={model_id}&pageSize={MAX_SAFE + 1}",
        f"/models?modelDbId={model_id}&page=1&pageSize={MAX_SAFE}",
        f"/models?modelDbId={model_id}&page=1_0",
        f"/models?modelDbId={model_id}&pageSize=1_0",
        f"/models?modelDbId={model_id}&page=%D9%A1",
        f"/models?modelDbId={model_id}&pageSize=%D9%A1",
        f"/models?modelDbId={model_id}&page=1e3",
        f"/models?modelDbId={model_id}&pageSize=1e3",
        f"/models?modelDbId={model_id}&page=%00",
        f"/models?modelDbId={model_id}&pageSize=%00",
    )
    for server in (args.a, args.b):
        for artifact in (*originals, unrelated):
            status, doc = request(server, "POST", "/models", artifact)
            stored = doc.get("result") if isinstance(doc, dict) else None
            if status != 200 or stored != artifact:
                raise AssertionError(
                    f"{server}: original model publication unsuccessful: {artifact!r}")
        for path, rows, index, size, total in controls:
            verify(server, path, rows, index, size, total)
        for path in invalid:
            status, _ = request(server, "GET", path)
            if status != 400:
                raise AssertionError(f"{server} {path}: expected HTTP 400, got {status}")
    print(f"PASS: {len(controls)} positive and {len(invalid)} invalid "
          "Model Registry pagination requests in each controlled runtime")


if __name__ == "__main__":
    main()

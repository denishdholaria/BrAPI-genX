#!/usr/bin/env python3
"""Mission 202: versioned model item readback on both project-owned runtimes.

Independent Python/TypeScript implementations, not external certification.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" / "BrAPI-GenX" /
           "Conformance" / "fixtures" / "model_submit.json")


def request(server, method, path, body=None):
    req = Request(server.rstrip("/") + path,
                  data=json.dumps(body).encode("utf-8") if body is not None else None,
                  method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urlopen(req, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        exc.read()
        return exc.code, None


def verify(server, originals):
    base = "/models/" + originals[0]["modelDbId"]
    for original in originals:
        code, body = request(server, "POST", "/models", original)
        if code != 200 or not isinstance(body, dict) or body.get("result") != original:
            raise AssertionError(f"{server}: model registration differs from original source")
    positives = (
        ("?version=1", originals[0]),
        ("?version=2", originals[1]),
        ("", originals[1]),
        ("?version=", originals[1]),
        ("?%76ersion=1", originals[0]),
        ("?unknown=one&unknown=two", originals[1]),
    )
    for suffix, original in positives:
        code, body = request(server, "GET", base + suffix)
        if code != 200 or not isinstance(body, dict) or body.get("result") != original:
            raise AssertionError(f"{server} {suffix}: incorrect original model version")
    for query in ("?version=1&version=2", "?version=1&version=1",
                  "?version=&version=1", "?version=1&%76ersion=2"):
        code, _ = request(server, "GET", base + query)
        if code != 400:
            raise AssertionError(f"{server} {query}: expected HTTP 400, got {code}")
    code, _ = request(server, "GET", base + "?version=not-registered")
    if code != 404:
        raise AssertionError(f"{server}: missing model version should return HTTP 404")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--a", required=True, help="controlled Python reference")
    parser.add_argument("--b", required=True, help="controlled TypeScript reference")
    args = parser.parse_args()
    source = json.loads(FIXTURE.read_text(encoding="utf-8"))
    model_id = "test-authority:model:item-" + uuid.uuid4().hex[:12]
    originals = []
    for version in ("1", "2"):
        original = copy.deepcopy(source)
        original.update(modelDbId=model_id, modelVersion=version,
                        modelName=f"Original model item version {version}",
                        artifactDigest=hashlib.sha256(
                            f"{model_id} version {version}".encode()).hexdigest(),
                        status="active")
        originals.append(original)
    for server in (args.a, args.b):
        verify(server, originals)
    print("PASS: model item-version readback, selectors and duplicate rejections in both references")


if __name__ == "__main__":
    main()

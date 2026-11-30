#!/usr/bin/env python3
"""Mission 204: source-exact filtered and paginated experimental collections.

Run against the already hosted Python reference, or with --loopback.
This validates full submitted source records, not only counts and identifiers.
Does not claim external interoperability, tenant isolation or durable storage.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
import uuid

CONF = (Path(__file__).resolve().parents[1] / "Specification" /
        "BrAPI-GenX" / "Conformance" / "fixtures")


def fixture(name):
    return json.loads((CONF / name).read_text(encoding="utf-8"))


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


def verify_exact_page(response, selected_originals, page=0, size=1000):
    """Fail on any altered, omitted, extra, reordered or leaked source field.

    The independently selected originals are captured from original POST
    bodies (plus the three documented server-assigned Ledger fields).
    Never derive expected source contents from the GET response under test.
    """
    if (type(page) is not int or page < 0 or
            type(size) is not int or size < 1):
        raise AssertionError("invalid expected page coordinates")
    if not isinstance(selected_originals, list) or any(
            not isinstance(row, dict) for row in selected_originals):
        raise AssertionError("original source selection unavailable")
    if not isinstance(response, dict):
        raise AssertionError("collection response is not an object")
    metadata = response.get("metadata")
    result = response.get("result")
    if not isinstance(metadata, dict) or not isinstance(result, dict):
        raise AssertionError("collection metadata or result unavailable")
    pagination = metadata.get("pagination")
    data = result.get("data")
    if not isinstance(pagination, dict) or not isinstance(data, list):
        raise AssertionError("collection pagination or data is malformed")
    count = len(selected_originals)
    fields = ("currentPage", "pageSize", "totalCount", "totalPages")
    if any(type(pagination.get(k)) is not int for k in fields):
        raise AssertionError("collection pagination has noninteger counts")
    expected_pagination = {
        "currentPage": page,
        "pageSize": size,
        "totalCount": count,
        "totalPages": (count + size - 1) // size if count else 0,
    }
    if pagination != expected_pagination:
        raise AssertionError("collection pagination differs from original selection")
    expected = selected_originals[page * size:(page + 1) * size]
    if data != expected:
        raise AssertionError("full source records, order or page slice changed")


def verify_server(server):
    suffix = uuid.uuid4().hex[:12]
    requests_checked = 0
    posts_checked = 0

    def publish(path, source, *, assigned_lot=None, position=None):
        nonlocal posts_checked
        status, response = request(server, "POST", path, source)
        record = response.get("result") if isinstance(response, dict) else None
        if status != 200 or not isinstance(record, dict):
            raise AssertionError(f"publication rejected or incomplete: {path} status {status}")
        if assigned_lot is None:
            if record != source:
                raise AssertionError(f"source publication changed record: {path}")
        else:
            if (record.get("seedLotDbId") != assigned_lot
                    or record.get("position") != position
                    or not isinstance(record.get("entryDbId"), str)
                    or not record["entryDbId"]
                    or set(record) != set(source) | {
                        "entryDbId", "seedLotDbId", "position"}
                    or any(record.get(k) != v for k, v in source.items())):
                raise AssertionError(f"ledger append lost original source identity: {path}")
        posts_checked += 1
        return copy.deepcopy(record)

    def check(path, selected, *, page=0, size=1000):
        nonlocal requests_checked
        status, response = request(server, "GET", path)
        if status != 200:
            raise AssertionError(f"GET {path} expected HTTP 200, received {status}")
        try:
            verify_exact_page(response, selected, page=page, size=size)
        except AssertionError as exc:
            raise AssertionError(f"GET {path}: {exc}") from exc
        requests_checked += 1

    # Matrix: independently unique variant-set identities isolate this test
    # even when earlier live probes have already populated the reference.
    matrix_source = fixture("matrix_submit.json")
    set_a, set_b = f"VS_204_{suffix}_A", f"VS_204_{suffix}_B"
    matrices = []
    for index, (variant_set, fmt) in enumerate((
            (set_a, "VCF"), (set_a, "BCF"), (set_a, "VCF"),
            (set_b, "VCF")), 1):
        body = copy.deepcopy(matrix_source)
        body.update(matrixDbId=f"test-authority:matrix:integrity-{suffix}-{index}",
                    variantSetDbId=variant_set, format=fmt,
                    fileURL=f"drs://example.org/objects/integrity-{suffix}-{index}",
                    fileDigest=hashlib.sha256(
                        f"matrix-integrity-{suffix}-{index}".encode()).hexdigest())
        body["provenance"]["algorithmVersion"] = f"integrity-{index}"
        matrices.append(publish("/variantmatrices", body))
    m_base = f"/variantmatrices?variantSetDbId={set_a}"
    check(m_base, matrices[:3])
    check(m_base + "&format=VCF", [matrices[0], matrices[2]])
    check(m_base + "&format=VCF&page=0&pageSize=1",
          [matrices[0], matrices[2]], size=1)
    check(m_base + "&format=VCF&page=1&pageSize=1",
          [matrices[0], matrices[2]], page=1, size=1)
    check(m_base + "&format=VCF&page=2&pageSize=1",
          [matrices[0], matrices[2]], page=2, size=1)
    check(m_base + "&format=BCF", [matrices[1]])
    check(f"/variantmatrices?variantSetDbId={set_b}&format=VCF", [matrices[3]])
    check(m_base + "&format=OTHER", [])

    # FAIR Package: unique test-only license references isolate queries from
    # unrelated historical packages; preserve identifiers and provenance.
    package_source = fixture("package_submit.json")
    license_a = f"https://example.org/licenses/source204-{suffix}-A"
    license_b = f"https://example.org/licenses/source204-{suffix}-B"
    packages = []
    for index, (rights, license_ref) in enumerate((
            ("open", license_a), ("restricted", license_a),
            ("open", license_a), ("open", license_b)), 1):
        body = copy.deepcopy(package_source)
        body.update(packageDbId=f"test-authority:package:integrity-{suffix}-{index}",
                    title=f"Package source integrity {suffix}-{index}",
                    accessRights=rights, license=license_ref)
        body["provenance"]["algorithmVersion"] = f"integrity-{index}"
        packages.append(publish("/fair-packages", body))
    p_base = f"/fair-packages?license={quote(license_a, safe='')}"
    check(p_base, packages[:3])
    check(p_base + "&accessRights=open", [packages[0], packages[2]])
    check(p_base + "&accessRights=open&page=0&pageSize=1",
          [packages[0], packages[2]], size=1)
    check(p_base + "&accessRights=open&page=1&pageSize=1",
          [packages[0], packages[2]], page=1, size=1)
    check(p_base + "&accessRights=open&page=2&pageSize=1",
          [packages[0], packages[2]], page=2, size=1)
    check(p_base + "&accessRights=restricted", [packages[1]])
    check(f"/fair-packages?license={quote(license_b, safe='')}&accessRights=open",
          [packages[3]])
    check(p_base + "&accessRights=embargoed", [])

    # Ledger: original per-lot positions remain absolute after filtering,
    # and unrelated seed lots must never enter the selected source list.
    ledger_source = fixture("ledger_submit.json")
    lot_a, lot_b = f"LOT-204-{suffix}", f"LOT-204-OTHER-{suffix}"
    ledger = []
    for index, (entry_type, quantity) in enumerate((
            ("move", "11.000"), ("adjust", "22.000"),
            ("move", "33.000"), ("handoff", "44.000")), 1):
        body = copy.deepcopy(ledger_source)
        body.update(entryType=entry_type, quantity=quantity,
                    idempotencyKey=str(uuid.uuid4()))
        body["provenance"]["algorithmVersion"] = f"integrity-{index}"
        ledger.append(publish(f"/seedlots/{lot_a}/ledger", body,
                              assigned_lot=lot_a, position=index - 1))
    other = copy.deepcopy(ledger_source)
    other.update(entryType="move", quantity="99.000",
                 idempotencyKey=str(uuid.uuid4()))
    other_entry = publish(f"/seedlots/{lot_b}/ledger", other,
                          assigned_lot=lot_b, position=0)
    l_base = f"/seedlots/{lot_a}/ledger"
    check(l_base, ledger)
    check(l_base + "?entryType=move", [ledger[0], ledger[2]])
    check(l_base + "?entryType=move&page=0&pageSize=1",
          [ledger[0], ledger[2]], size=1)
    check(l_base + "?entryType=move&page=1&pageSize=1",
          [ledger[0], ledger[2]], page=1, size=1)
    check(l_base + "?entryType=move&page=2&pageSize=1",
          [ledger[0], ledger[2]], page=2, size=1)
    check(l_base + "?entryType=adjust", [ledger[1]])
    check(l_base + "?entryType=handoff", [ledger[3]])
    check(l_base + "?entryType=trade", [])
    check(f"/seedlots/{lot_b}/ledger", [other_entry])
    check(f"/seedlots/LOT-204-UNKNOWN-{suffix}/ledger", [])

    if posts_checked != 13 or requests_checked != 26:
        raise AssertionError("a required source integrity scenario was skipped")
    return posts_checked, requests_checked


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", help="running experimental Python reference base URL")
    parser.add_argument("--loopback", action="store_true",
                        help="start one isolated project-owned in-memory Python reference")
    args = parser.parse_args()
    if bool(args.server) == bool(args.loopback):
        parser.error("choose exactly one of --server or --loopback")
    if args.loopback:
        from genx_test_server import create_server
        server = create_server(port=0, init_from_env=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            posts, reads = verify_server(
                f"http://127.0.0.1:{server.server_port}/genx/v1")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    else:
        posts, reads = verify_server(args.server)
    print(f"PASS: {posts} original source publications and {reads} "
          "filter/page integrity readbacks across Matrix, FAIR Package and Ledger")


if __name__ == "__main__":
    main()

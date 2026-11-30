#!/usr/bin/env python3
"""Mission 205: independent source-backed Telemetry boundary verification.

Run against the controlled hosted Python reference or one isolated loopback.
Tests established prototype semantics, not a production time-series platform.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
import uuid

from verify_filtered_collection_source_integrity import verify_exact_page

FIXTURE = (Path(__file__).resolve().parents[1] / "Specification" /
           "BrAPI-GenX" / "Conformance" / "fixtures" / "telemetry_batch.json")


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


def params(**values):
    # Percent-encode offsets: an unescaped '+' is a space in a query string.
    return "&".join(f"{key}={quote(str(value), safe='')}"
                    for key, value in values.items())


def buckets(aggregation, windows):
    return [
        {"windowStart": stamp, "aggregation": aggregation,
         "value": value, "sampleCount": count}
        for stamp, value, count in windows
    ]


def verify_server(server):
    source = json.loads(FIXTURE.read_text(encoding="utf-8"))[0]
    tag = uuid.uuid4().hex[:12]
    device = f"device-source205-{tag}"
    other_device = f"device-other205-{tag}"
    sensor = f"air-temperature205-{tag}"
    other_sensor = f"soil-temperature205-{tag}"
    source_times = (
        ("2026-09-07T07:59:59Z", 9.0),
        ("2026-09-07T08:00:00Z", 10.0),
        ("2026-09-07T08:00:30Z", 14.0),
        ("2026-09-07T08:01:00Z", 20.0),
        ("2026-09-07T08:03:59Z", 30.0),
        ("2026-09-07T08:04:00Z", 80.0),
    )
    original = []
    for i, (timestamp, value) in enumerate(source_times):
        point = copy.deepcopy(source)
        point.update(deviceDbId=device, sensorDbId=sensor,
                     timestamp=timestamp, value=value,
                     quality="suspect" if i == 4 else "good")
        point["provenance"]["algorithmVersion"] = f"boundary-{i}"
        original.append(point)
    foreign_sensor = copy.deepcopy(original[1])
    foreign_sensor.update(sensorDbId=other_sensor, value=900.0)
    foreign_device = copy.deepcopy(original[1])
    foreign_device.update(deviceDbId=other_device, value=800.0)
    batch = [*original, foreign_sensor, foreign_device]
    code, response = request(server, "POST", "/telemetry", batch)
    accepted = response.get("result") if isinstance(response, dict) else None
    if (code != 200 or accepted != {
            "appended": 8, "replayed": 0, "conflicts": []}):
        raise AssertionError(f"reference Telemetry publish was not source-exact: {accepted}")

    reads, rejects = 0, 0
    base = "/telemetry?" + params(deviceDbId=device, sensorDbId=sensor)
    from_utc = "2026-09-07T08:00:00Z"
    to_utc = "2026-09-07T08:04:00Z"
    q = "&" + params(**{"from": from_utc, "to": to_utc})
    q_offset = "&" + params(**{
        "from": "2026-09-07T13:30:00+05:30",
        "to": "2026-09-07T13:34:00+05:30"})
    range_records = original[1:5]
    mean60 = buckets("mean", [
        ("2026-09-07T08:00:00Z", 12.0, 2),
        ("2026-09-07T08:01:00Z", 20.0, 1),
        ("2026-09-07T08:03:00Z", 30.0, 1),
    ])
    count120 = buckets("count", [
        ("2026-09-07T08:00:00Z", 3, 3),
        ("2026-09-07T08:02:00Z", 1, 1),
    ])
    min60 = buckets("min", [
        ("2026-09-07T08:00:00Z", 10.0, 2),
        ("2026-09-07T08:01:00Z", 20.0, 1),
        ("2026-09-07T08:03:00Z", 30.0, 1),
    ])
    max60 = buckets("max", [
        ("2026-09-07T08:00:00Z", 14.0, 2),
        ("2026-09-07T08:01:00Z", 20.0, 1),
        ("2026-09-07T08:03:00Z", 30.0, 1),
    ])
    count60 = buckets("count", [
        ("2026-09-07T08:00:00Z", 2, 2),
        ("2026-09-07T08:01:00Z", 1, 1),
        ("2026-09-07T08:03:00Z", 1, 1),
    ])
    mean_all = buckets("mean", [
        ("2026-09-07T08:00:00Z", 18.5, 4),
    ])

    def check(path, sources, page=0, size=1000):
        nonlocal reads
        status, returned = request(server, "GET", path)
        if status != 200:
            raise AssertionError(f"GET {path} expected HTTP 200, got {status}")
        try:
            verify_exact_page(returned, sources, page, size)
        except AssertionError as exc:
            raise AssertionError(f"GET {path}: {exc}") from exc
        reads += 1

    def reject(path):
        nonlocal rejects
        status, _ = request(server, "GET", path)
        if status != 400:
            raise AssertionError(f"GET {path} expected HTTP 400, got {status}")
        rejects += 1

    # Raw source identity: inclusive start, exclusive end, time-zone offsets,
    # full nested provenance, other-sensor and other-device separation.
    check(base, original)
    check(base + q, range_records)
    check(base + q_offset, range_records)
    check(base + "&" + params(**{
        "from": "2026-09-07T08:00:30Z",
        "to": "2026-09-07T08:01:00Z"}), [original[2]])
    check(base + "&" + params(**{
        "from": to_utc, "to": to_utc}), [])
    check(base + "&" + params(**{
        "from": "2026-09-07T08:02:00Z",
        "to": "2026-09-07T08:03:00Z"}), [])
    check("/telemetry?" + params(deviceDbId=device, sensorDbId=other_sensor),
          [foreign_sensor])
    check("/telemetry?" + params(deviceDbId=other_device, sensorDbId=sensor),
          [foreign_device])
    check(base + q + "&page=0&pageSize=2", range_records, 0, 2)
    check(base + q + "&page=1&pageSize=2", range_records, 1, 2)
    check(base + "&" + params(**{"from": "2026-09-07T08:05:00Z"}), [])

    # Explicit recomputation: two points in the first bucket, an exact
    # boundary point in the next, and no manufactured bucket in the gap.
    check(base + q + "&aggregation=mean&windowSeconds=60", mean60)
    check(base + q_offset + "&aggregation=mean&windowSeconds=60", mean60)
    check(base + q + "&aggregation=mean&windowSeconds=60&page=0&pageSize=2",
          mean60, 0, 2)
    check(base + q + "&aggregation=mean&windowSeconds=60&page=1&pageSize=2",
          mean60, 1, 2)
    check(base + q + "&aggregation=count&windowSeconds=120", count120)
    check(base + q + "&aggregation=min&windowSeconds=60", min60)
    check(base + q + "&aggregation=max&windowSeconds=60", max60)
    check(base + q + "&aggregation=count&windowSeconds=60", count60)
    check(base + q + "&aggregation=mean", mean_all)
    check(base + q + "&aggregation=mean&windowSeconds=0", mean_all)

    for bad in ("windowSeconds=-1", "windowSeconds=not-int",
                "from=not-a-time", "to=not-a-time"):
        reject(base + "&" + bad)
    if reads != 21 or rejects != 4:
        raise AssertionError("a required Telemetry source boundary test was skipped")
    return len(batch), reads, rejects


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", help="running Python GenX reference URL")
    parser.add_argument("--loopback", action="store_true",
                        help="start one independent in-memory Python reference instance")
    args = parser.parse_args()
    if bool(args.server) == bool(args.loopback):
        parser.error("choose exactly one of --server or --loopback")
    if args.loopback:
        from genx_test_server import create_server
        server = create_server(port=0, init_from_env=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            n, reads, rejects = verify_server(
                f"http://127.0.0.1:{server.server_port}/genx/v1")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    else:
        n, reads, rejects = verify_server(args.server)
    print(f"PASS: {n} Telemetry source records, {reads} exact time/aggregate "
          f"readbacks and {rejects} invalid boundary checks")


if __name__ == "__main__":
    main()

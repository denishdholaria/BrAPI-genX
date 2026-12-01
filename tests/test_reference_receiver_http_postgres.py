"""Mission 215: sender/receiver with separate PostgreSQL service containers.

All network transport is local test-only HTTP; no production authorization or
independent vendor implementation is demonstrated. Receiver subprocess never
imports sender libraries and only sees GENX_RECEIVER_DSN.
"""
from __future__ import annotations

from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

from test_reference_receiver_postgres import (
    environment, source, committed_outbox, received, sender_state, expire_lease,
)

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "Scripts/reference_receiver_http.py"


@contextmanager
def bridge():
    env = os.environ.copy()
    token = secrets.token_hex(24)
    env["GENX_REFERENCE_HTTP_TEST_TOKEN"] = token
    p = subprocess.Popen(
        [sys.executable, str(BRIDGE)],
        cwd=ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1,
    )
    try:
        ready, _, _ = select.select([p.stdout], [], [], 10)
        if not ready:
            raise AssertionError("reference bridge did not become ready")
        line = p.stdout.readline()
        if not line:
            raise AssertionError("reference bridge exited before binding")
        port = json.loads(line)["port"]
        assert 0 < port < 65536
        yield f"http://127.0.0.1:{port}", token, p
    finally:
        if p.poll() is None:
            p.terminate()
        try:
            p.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate(timeout=8)


def post(url, token, endpoint, source_id, event_id,
         *, payload=None, fault=None, challenge=None):
    data = {"source_id": source_id, "event_id": str(event_id)}
    if endpoint == "deliver":
        data["payload"] = payload
        data["fault"] = fault
    req = Request(
        url + "/" + endpoint,
        data=json.dumps(data, sort_keys=True).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Reference-Test-Token": token if challenge is None else challenge,
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read())
    except HTTPError as exc:
        return exc.code, json.loads(exc.read())


def assert_transport_failure(callback):
    with pytest.raises((OSError, http.client.HTTPException, URLError)) as exc:
        callback()
    assert not isinstance(exc.value, HTTPError)


def test_commit_then_connection_loss_preserves_receiver_effect_and_sender_lease(environment):
    src = source(environment)
    committed, first = committed_outbox(environment)
    with bridge() as (url, token, process):
        assert post(url, token, "receipt", src, first.event_id) == (
            200, {"state": "missing"})
        # The HTTP server intentionally dies after receiver commit and before
        # sending a status. The caller must not treat this as a successful ack.
        assert_transport_failure(lambda: post(
            url, token, "deliver", src, first.event_id,
            payload=first.payload, fault="after_commit_before_reply"))
        assert process.wait(timeout=8) == 86

    assert received(environment, src, first.event_id) == (1, 1)
    assert sender_state(environment, first.event_id) == ("leased", 1)

    # A fresh server process using the independent receiver database can
    # reconcile after the previous process is gone.
    with bridge() as (url, token, process):
        assert post(url, token, "receipt", src, first.event_id) == (
            200, {"state": "applied"})
        expire_lease(environment, first.event_id)
        second = environment[1].lease_next("m215-recovered-sender")
        assert second.event_id == first.event_id
        assert second.lease_token != first.lease_token
        assert second.attempts == 2
        assert post(url, token, "deliver", src, second.event_id,
                    payload=second.payload) == (200, {"state": "duplicate"})
        assert not environment[1].acknowledge(
            first.event_id, first.lease_token)
        assert environment[1].acknowledge(
            second.event_id, second.lease_token)
        assert post(url, token, "receipt", src, second.event_id) == (
            200, {"state": "applied"})

    assert sender_state(environment, first.event_id) == ("delivered", 2)
    assert received(environment, src, first.event_id) == (1, 1)


def test_dropped_connection_before_commit_does_not_create_receiver_effect(environment):
    src = source(environment)
    _, first = committed_outbox(environment)
    with bridge() as (url, token, _):
        assert_transport_failure(lambda: post(
            url, token, "deliver", src, first.event_id,
            payload=first.payload, fault="drop_before_commit"))
        assert post(url, token, "receipt", src, first.event_id) == (
            200, {"state": "missing"})
        assert received(environment, src, first.event_id) == (0, 0)
        assert sender_state(environment, first.event_id) == ("leased", 1)
        assert post(url, token, "deliver", src, first.event_id,
                    payload=first.payload) == (200, {"state": "applied"})
        assert environment[1].acknowledge(first.event_id, first.lease_token)
    assert received(environment, src, first.event_id) == (1, 1)


def test_bridge_unavailable_does_not_implicitly_ack_sender(environment):
    src = source(environment)
    _, first = committed_outbox(environment)
    with bridge() as (url, token, process):
        assert post(url, token, "receipt", src, first.event_id) == (
            200, {"state": "missing"})
    # Socket is unavailable between server processes.
    assert_transport_failure(lambda: post(
        url, token, "deliver", src, first.event_id, payload=first.payload))
    assert sender_state(environment, first.event_id) == ("leased", 1)
    assert received(environment, src, first.event_id) == (0, 0)
    with bridge() as (url, token, _):
        assert post(url, token, "deliver", src, first.event_id,
                    payload=first.payload) == (200, {"state": "applied"})
        assert environment[1].acknowledge(first.event_id, first.lease_token)
    assert received(environment, src, first.event_id) == (1, 1)


def test_test_challenge_conflict_and_inconsistent_receipt_are_not_success(environment):
    import psycopg
    src = source(environment)
    _, first = committed_outbox(environment)
    with bridge() as (url, token, _):
        assert post(url, token, "deliver", src, first.event_id,
                    payload=first.payload, challenge="wrong") == (
                        403, {"state": "test-challenge-denied"})
        assert received(environment, src, first.event_id) == (0, 0)
        assert post(url, token, "deliver", src, first.event_id,
                    payload=first.payload) == (200, {"state": "applied"})
        altered = dict(first.payload, event="altered")
        assert post(url, token, "deliver", src, first.event_id,
                    payload=altered) == (409, {"state": "conflict"})
        assert received(environment, src, first.event_id) == (1, 1)
        assert environment[1].acknowledge(first.event_id, first.lease_token)

        orphan_id = uuid4()
        with psycopg.connect(os.environ["GENX_RECEIVER_DSN"]) as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO genx_reference_receiver_inbox "
                            "(source_id,event_id,payload) VALUES (%s,%s,%s)",
                            (src, orphan_id,
                             psycopg.types.json.Jsonb({"orphan": True})))
        assert post(url, token, "receipt", src, orphan_id) == (
            409, {"state": "inconsistent"})

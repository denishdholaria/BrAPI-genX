#!/usr/bin/env python3
"""Mission 215: disposable loopback-only HTTP bridge for the reference receiver.

This is NOT a deployable service, identity provider, D-22 authentication
profile, or public BrAPI/GenX wire contract. The test-only challenge is an
extra local safety guard, NOT proof of authorized delivery.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg

from reference_receiver import (
    DeliveryConflict, InjectedFailure, InconsistentReceipt, InvalidDelivery,
    deliver, isolated_dsn, parse_delivery, receipt, receipt_evidence,
)


def start_server() -> None:
    # Fail before listening if either disposable database contract or
    # the ephemeral test challenge is missing.
    dsn = isolated_dsn(os.environ)
    challenge = os.environ.get("GENX_REFERENCE_HTTP_TEST_TOKEN", "")
    if len(challenge) < 24:
        raise InvalidDelivery("test-only loopback challenge required")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            # Do not expose challenge values, payloads or connection strings.
            pass

        def reply(self, status: int, state: str, *,
                  evidence: dict | None = None) -> None:
            body = json.dumps(
                evidence if evidence is not None else {"state": state},
                separators=(",", ":"),
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path not in ("/deliver", "/receipt", "/evidence"):
                self.reply(404, "not-found")
                return
            supplied = self.headers.get("X-Reference-Test-Token", "")
            if not hmac.compare_digest(supplied, challenge):
                self.reply(403, "test-challenge-denied")
                return
            try:
                declared = int(self.headers.get("Content-Length", "-1"))
                if not (0 <= declared <= 70000):
                    raise InvalidDelivery("invalid request length")
                raw = self.rfile.read(declared)
                if len(raw) != declared:
                    raise InvalidDelivery("truncated request")
                def unique_keys(pairs):
                    out = {}
                    for k, v in pairs:
                        if k in out:
                            raise InvalidDelivery("duplicate request property")
                        out[k] = v
                    return out
                def reject_nonfinite(number):
                    raise InvalidDelivery("nonfinite number")
                envelope = json.loads(raw.decode("utf-8"),
                    object_pairs_hook=unique_keys, parse_constant=reject_nonfinite)
                if not isinstance(envelope, dict):
                    raise InvalidDelivery("request must be an object")
                mode = self.path[1:]
                if set(envelope) != ({"source_id", "event_id", "payload", "fault"}
                        if mode == "deliver" else {"source_id", "event_id"}):
                    raise InvalidDelivery("invalid request keys")
                fault = envelope.get("fault")
                if mode == "deliver" and fault not in (
                        None, "after_inbox", "drop_before_commit",
                        "after_commit_before_reply"):
                    raise InvalidDelivery("unsupported synthetic fault")
                if mode == "deliver" and not isinstance(envelope["payload"], dict):
                    raise InvalidDelivery("payload must be object")
                source_id, event_id, payload = parse_delivery(
                    envelope.get("source_id"), envelope.get("event_id"),
                    json.dumps(envelope["payload"]) if mode == "deliver" else None,
                    "deliver" if mode == "deliver" else "receipt",
                )
                if fault == "drop_before_commit":
                    # Simulate a connection loss with NO receiver mutation.
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                if mode == "deliver":
                    state = deliver(dsn, source_id, event_id, payload,
                        fault="after_inbox" if fault == "after_inbox" else None)
                    if fault == "after_commit_before_reply" and state == "applied":
                        os._exit(86)  # Durable receiver state, no HTTP acknowledgment.
                elif mode == "evidence":
                    claim = receipt_evidence(dsn, source_id, event_id)
                    self.reply(200, claim["state"], evidence=claim)
                    return
                else:
                    state = receipt(dsn, source_id, event_id)
                    if state == "inconsistent":
                        raise InconsistentReceipt("orphan receipt")
                self.reply(200, state)
            except (InvalidDelivery, ValueError, TypeError, UnicodeError):
                self.reply(400, "invalid")
            except DeliveryConflict:
                self.reply(409, "conflict")
            except InconsistentReceipt:
                self.reply(409, "inconsistent")
            except InjectedFailure:
                self.reply(503, "rolled-back")
            except psycopg.Error:
                self.reply(503, "receiver-unavailable")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    # Only a loopback ephemeral port is ever used. No externally reachable
    # interface, configurable bind address, or stable route is provided.
    print(json.dumps({"port": server.server_port}), flush=True)
    server.serve_forever(poll_interval=0.1)


if __name__ == "__main__":
    try:
        start_server()
    except InvalidDelivery:
        print("disposable reference receiver configuration rejected", file=sys.stderr)
        sys.exit(2)

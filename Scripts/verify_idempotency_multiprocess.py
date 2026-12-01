#!/usr/bin/env python3
"""Mission 209: real PostgreSQL, independent OS-process idempotency evidence.

This executable uses repository-owned Python store clients (not an independently
implemented API server). All writes are confined to one disposable database,
guarded by an explicit opt-in and a unique test namespace.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

ISOLATION_ENV = "GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED"
DSN_ENV = "GENX_IDEMPOTENCY_DSN"


def check_disposable_environment(env=None):
    env = os.environ if env is None else env
    if env.get(ISOLATION_ENV) != "1" or not env.get(DSN_ENV):
        raise ValueError(
            "Mission 209 requires explicit disposable PostgreSQL database "
            "opt-in and GENX_IDEMPOTENCY_DSN; never use production data")


def _identity(data):
    from brapi_genx.idempotency import IdempotencyIdentity
    return IdempotencyIdentity(
        tenant_id=uuid.UUID(data["tenant"]),
        client_id=uuid.UUID(data["client"]),
        principal_id=uuid.UUID(data["principal"]),
        operation_id=data["operation"],
        idempotency_key=data["key"])


def _identity_tuple(data):
    return (
        uuid.UUID(data["tenant"]), uuid.UUID(data["client"]),
        uuid.UUID(data["principal"]), data["operation"], data["key"],
    )


def worker_main(action, barrier=None):
    check_disposable_environment()
    from brapi_genx.idempotency import PostgresIdempotencyStore, LeaseOwnershipLostError
    payload = json.load(sys.stdin)
    store = PostgresIdempotencyStore(
        os.environ[DSN_ENV], lease_seconds=payload.get("leaseSeconds", 30))
    identity = _identity(payload["identity"])
    if barrier is not None:
        marker = Path(str(barrier) + "." + str(os.getpid()))
        marker.touch()
        deadline = time.monotonic() + 30
        while not Path(barrier).is_file():
            if time.monotonic() > deadline:
                raise TimeoutError("concurrent worker start barrier timed out")
            time.sleep(.005)
    try:
        if action == "claim":
            rec, disposition = store.claim(identity, payload["fingerprint"],
                                           lease_owner=payload["owner"])
            output = {
                "disposition": disposition,
                "status": rec.status.value,
                "owner": rec.lease_owner,
                "leaseToken": str(rec.lease_token) if rec.lease_token else None,
                "fingerprint": rec.request_fingerprint,
                "retryCount": rec.retry_count,
            }
        elif action == "complete":
            rec = store.complete(
                identity, payload["fingerprint"], uuid.UUID(payload["leaseToken"]),
                202, payload["response"])
            output = {"status": rec.status.value,
                      "response": rec.response_body,
                      "httpStatus": rec.response_http_status,
                      "leaseToken": str(rec.lease_token) if rec.lease_token else None}
        elif action == "fail":
            rec = store.fail(
                identity, payload["fingerprint"], uuid.UUID(payload["leaseToken"]),
                retryable=payload.get("retryable", True),
                failure_kind=payload.get("failureKind"),
                failure_info=payload.get("failureInfo"))
            output = {"status": rec.status.value,
                      "failureKind": rec.failure_kind,
                      "leaseToken": str(rec.lease_token) if rec.lease_token else None}
        elif action == "get":
            rec = store.get(identity)
            output = None if rec is None else {
                "status": rec.status.value, "fingerprint": rec.request_fingerprint,
                "response": rec.response_body, "httpStatus": rec.response_http_status,
                "owner": rec.lease_owner,
                "leaseToken": str(rec.lease_token) if rec.lease_token else None,
                "retryCount": rec.retry_count,
                "failureKind": rec.failure_kind,
            }
    except LeaseOwnershipLostError as exc:
        output = {"error": exc.code, "transition": exc.transition}
    else:
        if action not in ("claim", "complete", "fail", "get"):
            raise ValueError("unknown worker operation")
    print(json.dumps(output, sort_keys=True))


def spawn(action, payload, barrier=None):
    cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", action]
    if barrier is not None:
        cmd += ["--barrier", str(barrier)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=os.environ.copy())
    proc.stdin.write(json.dumps(payload))
    proc.stdin.close()
    proc.stdin = None
    return proc


def finish(proc):
    try:
        out, err = proc.communicate(timeout=35)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise AssertionError("PostgreSQL worker process hung")
    if proc.returncode != 0:
        raise AssertionError(
            f"PostgreSQL worker failed with exit {proc.returncode}: {err[-3000:]}")
    try:
        return json.loads(out.strip())
    except ValueError as exc:
        raise AssertionError(f"worker emitted non-JSON evidence: {out[-1000:]}") from exc


def single(action, payload):
    return finish(spawn(action, payload))


def simultaneous_claims(payloads):
    with tempfile.TemporaryDirectory(prefix="genx-m209-barrier-") as tmp:
        barrier = Path(tmp) / "release"
        workers = [spawn("claim", payload, barrier) for payload in payloads]
        try:
            deadline = time.monotonic() + 30
            while len(list(barrier.parent.glob("release.*"))) != len(workers):
                if any(p.poll() is not None for p in workers):
                    raise AssertionError("worker exited before the start barrier")
                if time.monotonic() > deadline:
                    raise AssertionError("independent workers did not reach barrier")
                time.sleep(.01)
            barrier.touch()
            return [finish(p) for p in workers]
        finally:
            for p in workers:
                if p.poll() is None:
                    p.kill()
                    p.wait(timeout=5)


def new_identity(run, key, **overrides):
    identity = {
        "tenant": str(uuid.uuid4()), "client": str(uuid.uuid4()),
        "principal": str(uuid.uuid4()),
        "operation": "genxSubmitAsyncJob",
        "key": f"m209-{run}-{key}"}
    identity.update(overrides)
    return identity


def make_payload(identity, fingerprint="m209-fp", owner=None, lease=30):
    return {
        "identity": identity, "fingerprint": fingerprint,
        "owner": owner or str(uuid.uuid4()), "leaseSeconds": lease}


def assert_dispositions(results, expected):
    actual = sorted(result["disposition"] for result in results)
    if actual != sorted(expected):
        raise AssertionError(f"wrong independent process decisions: {actual}")


def run_process_evidence():
    check_disposable_environment()
    from brapi_genx.idempotency import PostgresIdempotencyStore
    import psycopg
    run = uuid.uuid4().hex[:12]
    store = PostgresIdempotencyStore(os.environ[DSN_ENV], lease_seconds=3)
    store.migrate()  # allowed only for explicitly marked disposable database
    scenarios = []
    try:
        # Barrier synchronizes independently launched Python OS processes.
        ident = new_identity(run, "same")
        same = [make_payload(ident, "identical", lease=20) for _ in range(8)]
        simultaneous = simultaneous_claims(same)
        assert_dispositions(simultaneous, ["acquired"] + ["in_progress"] * 7)
        winner = next(r for r in simultaneous if r["disposition"] == "acquired")
        if winner["status"] != "in_progress":
            raise AssertionError("winner did not hold execution lease")
        if single("get", same[0])["owner"] != winner["owner"]:
            raise AssertionError("independent process did not see winning lease")
        response = {"jobDbId": "JOB_M209", "original": run,
                    "nested": {"source": "durable-pg", "amount": "12.350"}}
        complete = single("complete", {
            **same[0], "leaseToken": winner["leaseToken"], "response": response})
        if complete != {"status": "completed", "response": response,
                        "httpStatus": 202, "leaseToken": None}:
            raise AssertionError("completed response changed before process exit")
        # A fresh interpreter/process observes the committed response.
        record = single("get", same[0])
        if record["status"] != "completed" or record["response"] != response:
            raise AssertionError("committed record unavailable in restarted process")
        replay = single("claim", make_payload(ident, "identical"))
        conflict = single("claim", make_payload(ident, "different"))
        if replay["disposition"] != "replay" or conflict["disposition"] != "conflict":
            raise AssertionError("committed idempotency identity not retained")
        scenarios.append("same-key-eight-process-atomic-claim-and-replay")

        # Competing fingerprints: the losing body never wins the key.
        collision = new_identity(run, "conflict")
        contest = simultaneous_claims([
            make_payload(collision, "fp-A", lease=20),
            make_payload(collision, "fp-B", lease=20)])
        assert_dispositions(contest, ["acquired", "conflict"])
        leader = next(r for r in contest if r["disposition"] == "acquired")
        loser = next(r for r in contest if r["disposition"] == "conflict")
        if (leader["fingerprint"] != loser["fingerprint"]
                or leader["fingerprint"] not in ("fp-A", "fp-B")):
            raise AssertionError("conflicting fingerprint was not rejected atomically")
        scenarios.append("conflicting-process-fingerprints")

        # The database namespace incorporates all four identity dimensions.
        anchor = new_identity(run, "boundary")
        variations = [
            anchor,
            {**anchor, "tenant": str(uuid.uuid4())},
            {**anchor, "client": str(uuid.uuid4())},
            {**anchor, "principal": str(uuid.uuid4())},
            {**anchor, "operation": "genxRegisterModelVersion"},
        ]
        for i, variant in enumerate(variations):
            p = make_payload(variant, f"same-content-{i}")
            if single("claim", p)["disposition"] != "acquired":
                raise AssertionError(f"namespace member {i} did not isolate claim")
            output = {"identityIndex": i, "marker": run}
            single("complete", {
                **p, "leaseToken": single("get", p)["leaseToken"], "response": output})
        for i, variant in enumerate(variations):
            found = single("get", make_payload(variant, f"same-content-{i}"))
            if found["response"] != {"identityIndex": i, "marker": run}:
                raise AssertionError("cross-namespace response disclosure")
        scenarios.append("tenant-client-principal-operation-store-namespace")

        # A worker process disappears while holding a short lease. A same-name
        # replacement receives a new token; the stale process cannot complete
        # or fail after takeover, and raw SQL readback remains unchanged.
        crash = new_identity(run, "crash")
        same_owner = "reused-worker-name"
        old_payload = make_payload(crash, "recovery", owner=same_owner, lease=2)
        claimed = single("claim", old_payload)
        if claimed["disposition"] != "acquired" or not claimed["leaseToken"]:
            raise AssertionError("initial fenced lease acquisition failed")
        while_live = single("claim", make_payload(
            crash, "recovery", owner="replacement-waiter", lease=2))
        if while_live["disposition"] != "in_progress":
            raise AssertionError("live lease was incorrectly stolen")
        time.sleep(2.6)
        replacement_payload = make_payload(
            crash, "recovery", owner=same_owner, lease=5)
        reclaimed = single("claim", replacement_payload)
        if (reclaimed["disposition"] != "acquired"
                or reclaimed["owner"] != same_owner
                or reclaimed["retryCount"] < 1
                or reclaimed["leaseToken"] == claimed["leaseToken"]):
            raise AssertionError("expired same-owner claim did not rotate token")

        stale_complete = single("complete", {
            **old_payload, "leaseToken": claimed["leaseToken"],
            "response": {"stale": "completion"}})
        stale_fail = single("fail", {
            **old_payload, "leaseToken": claimed["leaseToken"],
            "retryable": True, "failureKind": "stale-worker"})
        if stale_complete.get("error") != "IDEMPOTENCY_LEASE_LOST":
            raise AssertionError("stale completion was not rejected structurally")
        if stale_fail.get("error") != "IDEMPOTENCY_LEASE_LOST":
            raise AssertionError("stale failure was not rejected structurally")

        # Independent raw SQL inspection after both stale attempts.
        with psycopg.connect(os.environ[DSN_ENV]) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, lease_owner, lease_token, response_body, "
                    "failure_kind, failure_info, retry_count "
                    "FROM genx_idempotency_records WHERE tenant_id=%s AND client_id=%s "
                    "AND principal_id=%s AND operation_id=%s AND idempotency_key=%s",
                    _identity_tuple(crash),
                )
                fenced_row = cur.fetchone()
        if (fenced_row is None or fenced_row[0] != "in_progress"
                or fenced_row[1] != same_owner
                or str(fenced_row[2]) != reclaimed["leaseToken"]
                or fenced_row[3] is not None or fenced_row[4] is not None
                or fenced_row[5] is not None
                or fenced_row[6] != reclaimed["retryCount"]):
            raise AssertionError("stale worker mutated replacement's durable row")

        accepted = single("complete", {
            **replacement_payload, "leaseToken": reclaimed["leaseToken"],
            "response": {"accepted": "replacement"}})
        if accepted.get("status") != "completed":
            raise AssertionError("replacement token could not complete")
        duplicate = single("complete", {
            **replacement_payload, "leaseToken": reclaimed["leaseToken"],
            "response": {"duplicate": True}})
        post_complete_fail = single("fail", {
            **replacement_payload, "leaseToken": reclaimed["leaseToken"],
            "retryable": True, "failureKind": "after-complete"})
        forged = single("complete", {
            **replacement_payload, "leaseToken": str(uuid.uuid4()),
            "response": {"forged": True}})
        if any(x.get("error") != "IDEMPOTENCY_LEASE_LOST"
               for x in (duplicate, post_complete_fail, forged)):
            raise AssertionError("duplicate, post-completion or forged token was accepted")
        final = single("get", old_payload)
        if (final["status"] != "completed"
                or final["response"] != {"accepted": "replacement"}
                or final["failureKind"] is not None
                or final["leaseToken"] is not None):
            raise AssertionError("stale attempts changed final accepted response")
        scenarios.append("same-owner-stale-complete-fail-forged-token-and-raw-readback")

        # Strict expiry-before-takeover: an expired token is rejected even
        # when no replacement has yet acquired the row.
        expiry = new_identity(run, "expiry")
        expiry_payload = make_payload(expiry, "expiry-fp", owner="expiry-owner", lease=2)
        expired_claim = single("claim", expiry_payload)
        if expired_claim["disposition"] != "acquired":
            raise AssertionError("pre-takeover claim failed")
        time.sleep(2.6)
        expired_complete = single("complete", {
            **expiry_payload, "leaseToken": expired_claim["leaseToken"],
            "response": {"late": True}})
        if expired_complete.get("error") != "IDEMPOTENCY_LEASE_LOST":
            raise AssertionError("expired token completed before takeover")
        before_takeover = single("get", expiry_payload)
        if (before_takeover["status"] != "in_progress"
                or before_takeover["leaseToken"] != expired_claim["leaseToken"]
                or before_takeover["response"] is not None):
            raise AssertionError("expiry rejection mutated the active row")
        expiry_replacement_payload = make_payload(
            expiry, "expiry-fp", owner="expiry-replacement", lease=5)
        expiry_replacement = single("claim", expiry_replacement_payload)
        if (expiry_replacement["disposition"] != "acquired"
                or expiry_replacement["leaseToken"] == expired_claim["leaseToken"]):
            raise AssertionError("expired claim was not fenced on takeover")
        expiry_completed = single("complete", {
            **expiry_replacement_payload,
            "leaseToken": expiry_replacement["leaseToken"],
            "response": {"accepted": "after-expiry"}})
        if expiry_completed.get("status") != "completed":
            raise AssertionError("replacement failed after strict expiry")
        scenarios.append("strict-expiry-before-takeover-and-recovery")

        # Independently inspect database evidence, not only client results.
        with psycopg.connect(os.environ[DSN_ENV]) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT idempotency_key, count(*) FROM genx_idempotency_records "
                    "WHERE idempotency_key LIKE %s "
                    "GROUP BY idempotency_key ORDER BY idempotency_key",
                    (f"m209-{run}-%",))
                result = dict(cur.fetchall())
        expect = {f"m209-{run}-{key}": count for key, count in [
            ("same", 1), ("conflict", 1), ("boundary", 5), ("crash", 1),
            ("expiry", 1)]}
        if result != expect:
            raise AssertionError(f"database namespace counts changed: {result}")
        scenarios.append("independent-persistent-row-count")

        return {"scope": "repository-owned Python clients + real disposable PostgreSQL",
                "separateOsProcesses": 8,
                "scenarios": scenarios,
                "authenticationEnforced": False,
                "independentApiServiceVerified": False,
                "databaseRestartVerified": False}
    finally:
        # Never purge the database. Delete only the unique scenario key prefix.
        with psycopg.connect(os.environ[DSN_ENV]) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM genx_idempotency_records WHERE idempotency_key LIKE %s",
                    (f"m209-{run}-%",))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=("claim", "complete", "fail", "get"),
                        help="internal independent-process client mode")
    parser.add_argument("--barrier", help="internal concurrent release file")
    parser.add_argument("--disposable-db", action="store_true",
                        help="explicitly acknowledge a disposable PostgreSQL test database")
    args = parser.parse_args()
    if args.worker:
        worker_main(args.worker, args.barrier)
        return
    if not args.disposable_db:
        parser.error("--disposable-db must be supplied explicitly")
    result = run_process_evidence()
    print("PASS Mission 209 process/persistence evidence: " +
          json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

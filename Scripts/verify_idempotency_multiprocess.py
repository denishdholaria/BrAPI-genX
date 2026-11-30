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


def worker_main(action, barrier=None):
    check_disposable_environment()
    from brapi_genx.idempotency import PostgresIdempotencyStore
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
    if action == "claim":
        rec, disposition = store.claim(identity, payload["fingerprint"],
                                       lease_owner=payload["owner"])
        output = {
            "disposition": disposition,
            "status": rec.status.value,
            "owner": rec.lease_owner,
            "fingerprint": rec.request_fingerprint,
            "retryCount": rec.retry_count,
        }
    elif action == "complete":
        rec = store.complete(identity, payload["fingerprint"], 202,
                             payload["response"])
        output = {"status": rec.status.value,
                  "response": rec.response_body,
                  "httpStatus": rec.response_http_status}
    elif action == "get":
        rec = store.get(identity)
        output = None if rec is None else {
            "status": rec.status.value, "fingerprint": rec.request_fingerprint,
            "response": rec.response_body, "httpStatus": rec.response_http_status,
            "owner": rec.lease_owner, "retryCount": rec.retry_count}
    else:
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
        complete = single("complete", {**same[0], "response": response})
        if complete != {"status": "completed", "response": response,
                        "httpStatus": 202}:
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
            single("complete", {**p, "response": output})
        for i, variant in enumerate(variations):
            found = single("get", make_payload(variant, f"same-content-{i}"))
            if found["response"] != {"identityIndex": i, "marker": run}:
                raise AssertionError("cross-namespace response disclosure")
        scenarios.append("tenant-client-principal-operation-store-namespace")

        # A worker process disappears while holding a short lease. Another
        # process cannot take it until its expiry, then can reclaim.
        crash = new_identity(run, "crash")
        claimed = single("claim", make_payload(crash, "recovery", owner="dead-process",
                                                lease=2))
        if claimed["disposition"] != "acquired":
            raise AssertionError("initial lease acquisition failed")
        while_live = single("claim", make_payload(
            crash, "recovery", owner="replacement-process", lease=2))
        if while_live["disposition"] != "in_progress":
            raise AssertionError("live lease was incorrectly stolen")
        time.sleep(2.6)
        reclaimed = single("claim", make_payload(
            crash, "recovery", owner="replacement-process", lease=5))
        if (reclaimed["disposition"] != "acquired"
                or reclaimed["owner"] != "replacement-process"
                or reclaimed["retryCount"] < 1):
            raise AssertionError("expired worker lease was not recovered")
        scenarios.append("abandoned-worker-lease-expiry-recovery")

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
            ("same", 1), ("conflict", 1), ("boundary", 5), ("crash", 1)]}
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
    parser.add_argument("--worker", choices=("claim", "complete", "get"),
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

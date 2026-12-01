import { test, expect, beforeAll } from "bun:test";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { PostgresIdempotencyStore, LeaseOwnershipLostError } from "./store";

const DSN = process.env.GENX_IDEMPOTENCY_DSN || "postgresql://postgres:postgres@localhost/brapi_genx_idempotency";
const PYTHON_WORKER = fileURLToPath(
  new URL("../../Scripts/verify_idempotency_multiprocess.py", import.meta.url),
);

function uuid(): string {
  return crypto.randomUUID();
}

function ident() {
  return {
    tenantId: uuid(),
    clientId: uuid(),
    principalId: uuid(),
    operationId: "genxSubmitAsyncJob",
    idempotencyKey: "key-" + uuid(),
  };
}

function pythonPayload(identity: ReturnType<typeof ident>, fingerprint: string,
                       owner = "python-worker", leaseSeconds = 2) {
  return {
    identity: {
      tenant: identity.tenantId,
      client: identity.clientId,
      principal: identity.principalId,
      operation: identity.operationId,
      key: identity.idempotencyKey,
    },
    fingerprint,
    owner,
    leaseSeconds,
  };
}

function pythonWorker(action: "claim" | "complete" | "fail" | "get",
                      payload: Record<string, unknown>): any {
  const result = spawnSync("python", [PYTHON_WORKER, "--worker", action], {
    input: JSON.stringify(payload),
    encoding: "utf8",
    env: process.env,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`Python idempotency worker failed: ${result.stderr}`);
  }
  return JSON.parse(result.stdout.trim());
}

let store: PostgresIdempotencyStore;
beforeAll(async () => {
  store = new PostgresIdempotencyStore(DSN, 7 * 86400000, 30 * 86400000, 2);
  await store.migrate();
  await store.purge();
});

test("new claim and complete", async () => {
  const i = ident();
  const { record, disposition } = await store.claim(i, "fp1");
  expect(disposition).toBe("acquired");
  expect(record.leaseToken).toBeTruthy();
  await store.complete(i, "fp1", record.leaseToken!, 202, { jobDbId: "JOB_0001" });
  const rec = await store.get(i);
  expect(rec?.status).toBe("completed");
  expect(rec?.leaseToken).toBeNull();
  expect(rec?.responseBody).toEqual({ jobDbId: "JOB_0001" });
});

test("replay same fingerprint", async () => {
  const i = ident();
  const claim = await store.claim(i, "fp1");
  await store.complete(i, "fp1", claim.record.leaseToken!, 200, { ok: true });
  const { disposition } = await store.claim(i, "fp1");
  expect(disposition).toBe("replay");
});

test("conflict different fingerprint", async () => {
  const i = ident();
  const claim = await store.claim(i, "fp1");
  await store.complete(i, "fp1", claim.record.leaseToken!, 200, { ok: true });
  const { disposition } = await store.claim(i, "fp2");
  expect(disposition).toBe("conflict");
});

test("concurrent reservation only one acquired", async () => {
  const i = ident();
  const run = async () => {
    const r = await store.claim(i, "fp1");
    return r.disposition;
  };
  const [a, b] = await Promise.all([run(), run()]);
  const sorted = [a, b].sort();
  expect(sorted).toEqual(["acquired", "in_progress"]);
});

test("lease expiry recovery rotates token", async () => {
  const i = ident();
  const r1 = await store.claim(i, "fp1", "jcs-rfc8785:v1", "procA");
  expect(r1.disposition).toBe("acquired");
  await new Promise((res) => setTimeout(res, 2500));
  const r2 = await store.claim(i, "fp1", "jcs-rfc8785:v1", "procB");
  expect(r2.disposition).toBe("acquired");
  expect(r2.record.leaseOwner).toBe("procB");
  expect(r2.record.leaseToken).not.toBe(r1.record.leaseToken);
  await store.complete(i, "fp1", r2.record.leaseToken!, 202, { accepted: "B" });
});

test("tenant isolation", async () => {
  const i = ident();
  const first = await store.claim(i, "fp1");
  await store.complete(i, "fp1", first.record.leaseToken!, 200, { secret: "A" });
  const i2 = { ...i, tenantId: uuid() };
  const { disposition } = await store.claim(i2, "fp1");
  expect(disposition).toBe("acquired");
});

test("failure semantics retryable", async () => {
  const i = ident();
  const first = await store.claim(i, "fp1");
  const r = await store.fail(i, "fp1", first.record.leaseToken!, true, "business", { msg: "boom" });
  expect(r.status).toBe("retryable_failure");
  expect(r.leaseToken).toBeNull();
  const c = await store.claim(i, "fp1");
  expect(c.disposition).toBe("acquired");
  expect(c.record.leaseToken).not.toBe(first.record.leaseToken);
  await store.complete(i, "fp1", c.record.leaseToken!, 200, { retry: "accepted" });
});

test("fingerprint profile persisted", async () => {
  const i = ident();
  const claim = await store.claim(i, "fp1");
  await store.complete(i, "fp1", claim.record.leaseToken!, 200, { ok: true });
  const rec = await store.get(i);
  expect(rec?.canonicalizationProfile).toBe("jcs-rfc8785:v1");
  expect(rec?.fingerprintAlgorithm).toBe("sha256");
});

test("stale completion and failure cannot overwrite a same-owner replacement", async () => {
  const i = ident();
  const owner = "reused-worker-name";
  const first = await store.claim(i, "fence-fingerprint", "jcs-rfc8785:v1", owner);
  expect(first.record.leaseToken).toBeTruthy();
  await new Promise((res) => setTimeout(res, 2500));
  const second = await store.claim(i, "fence-fingerprint", "jcs-rfc8785:v1", owner);
  expect(second.disposition).toBe("acquired");
  expect(second.record.leaseToken).not.toBe(first.record.leaseToken);

  await expect(store.complete(i, "fence-fingerprint", first.record.leaseToken!, 202,
    { stale: "completion" })).rejects.toBeInstanceOf(LeaseOwnershipLostError);
  await expect(store.fail(i, "fence-fingerprint", first.record.leaseToken!, true,
    "stale-worker")).rejects.toBeInstanceOf(LeaseOwnershipLostError);
  await expect(store.complete(i, "fence-fingerprint", uuid(), 202,
    { forged: true })).rejects.toBeInstanceOf(LeaseOwnershipLostError);

  const unchanged = await store.get(i);
  expect(unchanged?.status).toBe("in_progress");
  expect(unchanged?.leaseOwner).toBe(owner);
  expect(unchanged?.leaseToken).toBe(second.record.leaseToken);
  expect(unchanged?.responseBody).toBeNull();
  expect(unchanged?.failureKind).toBeNull();

  await store.complete(i, "fence-fingerprint", second.record.leaseToken!, 202,
    { accepted: "B" });
  await expect(store.complete(i, "fence-fingerprint", second.record.leaseToken!, 202,
    { duplicate: true })).rejects.toBeInstanceOf(LeaseOwnershipLostError);
  await expect(store.fail(i, "fence-fingerprint", second.record.leaseToken!, true,
    "after-completion")).rejects.toBeInstanceOf(LeaseOwnershipLostError);
  const final = await store.get(i);
  expect(final?.status).toBe("completed");
  expect(final?.responseBody).toEqual({ accepted: "B" });
  expect(final?.failureKind).toBeNull();
});

test("expired lease is rejected before another worker takes over", async () => {
  const i = ident();
  const first = await store.claim(i, "expiry-fingerprint", "jcs-rfc8785:v1", "worker-A");
  await new Promise((res) => setTimeout(res, 2500));
  await expect(store.complete(i, "expiry-fingerprint", first.record.leaseToken!, 202,
    { late: true })).rejects.toBeInstanceOf(LeaseOwnershipLostError);
  const unchanged = await store.get(i);
  expect(unchanged?.status).toBe("in_progress");
  expect(unchanged?.leaseToken).toBe(first.record.leaseToken);
  expect(unchanged?.responseBody).toBeNull();
  const second = await store.claim(i, "expiry-fingerprint", "jcs-rfc8785:v1", "worker-B");
  expect(second.disposition).toBe("acquired");
  expect(second.record.leaseToken).not.toBe(first.record.leaseToken);
  await store.complete(i, "expiry-fingerprint", second.record.leaseToken!, 202,
    { accepted: "after-expiry" });
});

test("Python worker completes a TypeScript-acquired lease", async () => {
  const i = ident();
  const claim = await store.claim(i, "mixed-ts-python", "jcs-rfc8785:v1", "typescript");
  const result = pythonWorker("complete", {
    ...pythonPayload(i, "mixed-ts-python"),
    leaseToken: claim.record.leaseToken,
    response: { completedBy: "python" },
  });
  expect(result.status).toBe("completed");
  expect((await store.get(i))?.responseBody).toEqual({ completedBy: "python" });
});

test("TypeScript worker completes a Python-acquired lease", async () => {
  const i = ident();
  const payload = pythonPayload(i, "mixed-python-ts", "python");
  const claim = pythonWorker("claim", payload);
  expect(claim.disposition).toBe("acquired");
  expect(claim.leaseToken).toBeTruthy();
  await store.complete(i, "mixed-python-ts", claim.leaseToken, 202,
    { completedBy: "typescript" });
  expect((await store.get(i))?.responseBody).toEqual({ completedBy: "typescript" });
});

test("Python stale token is rejected after TypeScript takeover", async () => {
  const i = ident();
  const payload = pythonPayload(i, "mixed-stale", "same-worker", 2);
  const first = pythonWorker("claim", payload);
  expect(first.disposition).toBe("acquired");
  await new Promise((res) => setTimeout(res, 2500));
  const second = await store.claim(i, "mixed-stale", "jcs-rfc8785:v1", "same-worker");
  expect(second.disposition).toBe("acquired");
  expect(second.record.leaseToken).not.toBe(first.leaseToken);
  const stale = pythonWorker("complete", {
    ...payload, leaseToken: first.leaseToken, response: { stale: true },
  });
  expect(stale.error).toBe("IDEMPOTENCY_LEASE_LOST");
  await store.complete(i, "mixed-stale", second.record.leaseToken!, 202,
    { acceptedBy: "typescript" });
  expect((await store.get(i))?.responseBody).toEqual({ acceptedBy: "typescript" });
});

test("expired response is hidden and scrubbed while tombstone prevents retry", async () => {
  const { Client } = await import("pg");
  const i = ident();
  const claim = await store.claim(i, "m210-fp");
  const source = { sensitive: "expired", nested: { crop: "cotton" } };
  await store.complete(i, "m210-fp", claim.record.leaseToken!, 202, source, "application/json",
                       { "X-Private": "source" });
  expect((await store.get(i))?.responseBody).toEqual(source);
  const client = new Client({ connectionString: DSN });
  await client.connect();
  try {
    const keys = [i.tenantId, i.clientId, i.principalId, i.operationId, i.idempotencyKey];
    await client.query(
      "UPDATE genx_idempotency_records SET " +
      "response_expires_at=now()-interval '1 minute', " +
      "tombstone_expires_at=now()+interval '1 hour' " +
      "WHERE tenant_id=$1 AND client_id=$2 AND principal_id=$3 " +
      "AND operation_id=$4 AND idempotency_key=$5", keys,
    );
    const expired = await store.get(i);
    expect(expired?.status).toBe("completed");
    expect(expired?.responseBody).toBeNull();
    expect(expired?.responseHeaders).toBeNull();
    expect(expired?.responseContentType).toBeNull();
    expect(expired?.responseHttpStatus).toBeNull();
    const replay = await store.claim(i, "m210-fp");
    expect(replay.disposition).toBe("replay");
    expect(replay.record.responseBody).toBeNull();
    const conflict = await store.claim(i, "other-fp");
    expect(conflict.disposition).toBe("conflict");
    expect(conflict.record.responseBody).toBeNull();
    expect(await store.cleanupExpired()).toBe(0);
    const raw = await client.query(
      "SELECT status,response_body,response_headers,response_http_status," +
      "response_content_type,request_fingerprint FROM genx_idempotency_records " +
      "WHERE tenant_id=$1 AND client_id=$2 AND principal_id=$3 " +
      "AND operation_id=$4 AND idempotency_key=$5", keys,
    );
    expect(raw.rowCount).toBe(1);
    expect(raw.rows[0]).toEqual({
      status: "tombstoned", response_body: null, response_headers: null,
      response_http_status: null, response_content_type: null,
      request_fingerprint: "m210-fp",
    });
    const tombstone = await store.claim(i, "m210-fp");
    expect(tombstone.disposition).toBe("replay");
    expect(tombstone.record.responseBody).toBeNull();
    await client.query(
      "UPDATE genx_idempotency_records SET " +
      "tombstone_expires_at=now()-interval '1 minute' " +
      "WHERE tenant_id=$1 AND client_id=$2 AND principal_id=$3 " +
      "AND operation_id=$4 AND idempotency_key=$5", keys,
    );
    expect(await store.cleanupExpired()).toBeGreaterThanOrEqual(1);
    expect(await store.get(i)).toBeNull();
  } finally {
    await client.end();
  }
});

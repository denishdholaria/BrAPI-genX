// Persistent idempotency state machine for BrAPI-GenX — TypeScript/Bun (Slice 5).
// Shares genx_idempotency_records schema with the Python implementation.

import { Client } from "pg";

export type IdempotencyStatus =
  | "claimed"
  | "in_progress"
  | "completed"
  | "retryable_failure"
  | "terminal_failure"
  | "indeterminate"
  | "tombstoned";

export interface IdempotencyIdentity {
  tenantId: string;
  clientId: string;
  principalId: string;
  operationId: string;
  idempotencyKey: string;
}

export interface IdempotencyRecord {
  identity: IdempotencyIdentity;
  requestFingerprint: string;
  fingerprintAlgorithm: string;
  canonicalizationProfile: string;
  status: IdempotencyStatus;
  leaseOwner: string | null;
  leaseToken: string | null;
  leaseExpiresAt: Date | null;
  retryCount: number;
  createdAt: Date | null;
  updatedAt: Date | null;
  completedAt: Date | null;
  responseHttpStatus: number | null;
  responseBody: unknown;
  responseContentType: string | null;
  responseHeaders: Record<string, string> | null;
  responseExpiresAt: Date | null;
  tombstoneExpiresAt: Date | null;
  failureKind: string | null;
  failureInfo: unknown;
}

export type ClaimDisposition = "acquired" | "replay" | "conflict" | "in_progress";

export class LeaseOwnershipLostError extends Error {
  readonly code = "IDEMPOTENCY_LEASE_LOST";

  constructor(readonly transition: "complete" | "fail") {
    super(`${transition}: execution lease is no longer current or valid`);
    this.name = "LeaseOwnershipLostError";
  }
}

const COLUMNS =
  "tenant_id, client_id, principal_id, operation_id, idempotency_key, " +
  "request_fingerprint, fingerprint_algorithm, canonicalization_profile, status, " +
  "lease_owner, lease_token, lease_expires_at, retry_count, created_at, updated_at, completed_at, " +
  "response_http_status, response_body, response_content_type, response_headers, " +
  "response_expires_at, tombstone_expires_at, failure_kind, failure_info";

function rowToRecord(row: any): IdempotencyRecord {
  const responseExpiresAt = row.response_expires_at
    ? new Date(row.response_expires_at)
    : null;
  const responseWithheld = row.status === "tombstoned"
    || (responseExpiresAt !== null && responseExpiresAt.getTime() <= Date.now());
  return {
    identity: {
      tenantId: row.tenant_id,
      clientId: row.client_id,
      principalId: row.principal_id,
      operationId: row.operation_id,
      idempotencyKey: row.idempotency_key,
    },
    requestFingerprint: row.request_fingerprint,
    fingerprintAlgorithm: row.fingerprint_algorithm,
    canonicalizationProfile: row.canonicalization_profile,
    status: row.status as IdempotencyStatus,
    leaseOwner: row.lease_owner,
    leaseToken: row.lease_token,
    leaseExpiresAt: row.lease_expires_at ? new Date(row.lease_expires_at) : null,
    retryCount: row.retry_count ?? 0,
    createdAt: row.created_at ? new Date(row.created_at) : null,
    updatedAt: row.updated_at ? new Date(row.updated_at) : null,
    completedAt: row.completed_at ? new Date(row.completed_at) : null,
    responseHttpStatus: responseWithheld ? null : row.response_http_status,
    responseBody: responseWithheld ? null : (row.response_body ?? null),
    responseContentType: responseWithheld ? null : row.response_content_type,
    responseHeaders: responseWithheld ? null : (row.response_headers ?? null),
    responseExpiresAt,
    tombstoneExpiresAt: row.tombstone_expires_at ? new Date(row.tombstone_expires_at) : null,
    failureKind: row.failure_kind,
    failureInfo: row.failure_info ?? null,
  };
}

function now(): Date {
  return new Date();
}

export class PostgresIdempotencyStore {
  constructor(
    private dsn: string,
    private responseTtlMs: number = 7 * 86400000,
    private tombstoneTtlMs: number = 30 * 86400000,
    private leaseSeconds: number = 300,
  ) {}

  private async withClient<T>(fn: (c: Client) => Promise<T>): Promise<T> {
    const c = new Client({ connectionString: this.dsn });
    await c.connect();
    try {
      return await fn(c);
    } finally {
      await c.end();
    }
  }

  async migrate(): Promise<void> {
    const fs = await import("node:fs");
    const migrations = [
      new URL("../../migrations/0001_idempotency_state.sql", import.meta.url),
      new URL("../../migrations/0007_idempotency_claim_fencing.sql", import.meta.url),
    ];
    for (let index = 0; index < migrations.length; index += 1) {
      const sql = fs.readFileSync(migrations[index], "utf8");
      await this.withClient(async (c) => {
        try {
          await c.query(sql);
        } catch (e: any) {
          // 0001 predates the idempotent migration runner and may encounter
          // its already-installed constraints. 0007 is deliberately rerunnable.
          if (index !== 0 || !/already exists|duplicate/i.test(String(e?.message))) {
            throw e;
          }
        }
      });
    }
  }

  async purge(): Promise<void> {
    await this.withClient(async (c) => {
      await c.query("DELETE FROM genx_idempotency_records");
    });
  }

  async cleanupExpired(): Promise<number> {
    const n = now();
    return this.withClient(async (c) => {
      await c.query("BEGIN");
      try {
        await c.query(
          "UPDATE genx_idempotency_records SET status='tombstoned', " +
          "response_http_status=NULL, response_body=NULL, response_content_type=NULL, " +
          "response_headers=NULL, updated_at=$1 WHERE status='completed' " +
          "AND response_expires_at IS NOT NULL AND response_expires_at <= $1 " +
          "AND (tombstone_expires_at IS NULL OR tombstone_expires_at > $1)",
          [n],
        );
        const result = await c.query(
          "DELETE FROM genx_idempotency_records " +
          "WHERE tombstone_expires_at IS NOT NULL AND tombstone_expires_at < $1", [n]);
        await c.query("COMMIT");
        return result.rowCount ?? 0;
      } catch (error) {
        await c.query("ROLLBACK");
        throw error;
      }
    });
  }

  async claim(
    identity: IdempotencyIdentity,
    requestFingerprint: string,
    canonicalizationProfile: string = "jcs-rfc8785:v1",
    leaseOwner?: string,
  ): Promise<{ record: IdempotencyRecord; disposition: ClaimDisposition }> {
    const owner = leaseOwner ?? crypto.randomUUID();
    const leaseToken = crypto.randomUUID();
    const n = now();
    const insertSql =
      `INSERT INTO genx_idempotency_records (${COLUMNS}) VALUES (` +
      "$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11," +
      "clock_timestamp()+($12 * interval '1 second')," +
      "$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24" +
      `) RETURNING ${COLUMNS}`;
    const insertValues = [
      identity.tenantId, identity.clientId, identity.principalId,
      identity.operationId, identity.idempotencyKey, requestFingerprint,
      "sha256", canonicalizationProfile, "in_progress", owner, leaseToken,
      this.leaseSeconds, 0, n, n, null, null, null, null, null, null, null, null, null,
    ];

    // The database clock defines the lease interval; each acquisition gets
    // a fresh opaque token even when the diagnostic owner string is reused.
    try {
      const rec = await this.withClient(async (c) => {
        const result = await c.query(insertSql, insertValues);
        return rowToRecord(result.rows[0]);
      });
      return { record: rec, disposition: "acquired" };
    } catch (e: any) {
      if (!/duplicate|unique/i.test(String(e?.message))) throw e;
    }

    return this.withClient(async (c) => {
      await c.query("BEGIN");
      try {
        const sel = await c.query(
          `SELECT ${COLUMNS}, ` +
          "(lease_expires_at > clock_timestamp()) AS lease_valid, " +
          "COALESCE(tombstone_expires_at <= clock_timestamp(), FALSE) " +
          "AS tombstone_expired_db " +
          "FROM genx_idempotency_records WHERE tenant_id=$1 AND client_id=$2 " +
          "AND principal_id=$3 AND operation_id=$4 AND idempotency_key=$5 FOR UPDATE",
          [identity.tenantId, identity.clientId, identity.principalId,
           identity.operationId, identity.idempotencyKey],
        );
        if (sel.rowCount === 0) throw new Error("idempotency record vanished");
        const existing = rowToRecord(sel.rows[0]);
        const leaseValid = sel.rows[0].lease_valid === true;
        const tombstoneExpired = sel.rows[0].tombstone_expired_db === true;

        if (existing.requestFingerprint !== requestFingerprint) {
          await c.query("COMMIT");
          return { record: existing, disposition: "conflict" as ClaimDisposition };
        }

        if (tombstoneExpired) {
          await c.query(
            "DELETE FROM genx_idempotency_records WHERE tenant_id=$1 AND client_id=$2 " +
            "AND principal_id=$3 AND operation_id=$4 AND idempotency_key=$5",
            [identity.tenantId, identity.clientId, identity.principalId,
             identity.operationId, identity.idempotencyKey],
          );
          const ins = await c.query(insertSql, insertValues);
          await c.query("COMMIT");
          return { record: rowToRecord(ins.rows[0]), disposition: "acquired" as ClaimDisposition };
        }

        if (existing.status === "completed" || existing.status === "tombstoned") {
          await c.query("COMMIT");
          return { record: existing, disposition: "replay" as ClaimDisposition };
        }

        if (leaseValid && existing.leaseOwner && existing.leaseOwner !== owner) {
          await c.query("COMMIT");
          return { record: existing, disposition: "in_progress" as ClaimDisposition };
        }

        const upd = await c.query(
          "UPDATE genx_idempotency_records SET status=$1, lease_owner=$2, " +
          "lease_token=$3, lease_expires_at=clock_timestamp()+($4 * interval '1 second'), " +
          "updated_at=clock_timestamp(), retry_count=retry_count+1 " +
          "WHERE tenant_id=$5 AND client_id=$6 AND principal_id=$7 " +
          "AND operation_id=$8 AND idempotency_key=$9 " +
          `RETURNING ${COLUMNS}`,
          ["in_progress", owner, leaseToken, this.leaseSeconds,
           identity.tenantId, identity.clientId, identity.principalId,
           identity.operationId, identity.idempotencyKey],
        );
        if (upd.rowCount === 0) throw new Error("idempotency claim disappeared during reclaim");
        await c.query("COMMIT");
        return { record: rowToRecord(upd.rows[0]), disposition: "acquired" as ClaimDisposition };
      } catch (e) {
        await c.query("ROLLBACK");
        throw e;
      }
    });
  }

  async complete(
    identity: IdempotencyIdentity,
    requestFingerprint: string,
    leaseToken: string,
    responseHttpStatus: number,
    responseBody: unknown = null,
    responseContentType: string = "application/json",
    responseHeaders: Record<string, string> | null = null,
  ): Promise<IdempotencyRecord> {
    if (typeof leaseToken !== "string" || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(leaseToken)) {
      throw new TypeError("complete requires the UUID lease token returned by claim");
    }
    const n = now();
    const respExpires = new Date(n.getTime() + this.responseTtlMs);
    const tombExpires = new Date(n.getTime() + this.tombstoneTtlMs);
    return this.withClient(async (c) => {
      const r = await c.query(
        `UPDATE genx_idempotency_records SET status=$1, completed_at=$2, ` +
        "response_http_status=$3, response_body=$4, response_content_type=$5, " +
        "response_headers=$6, response_expires_at=$7, tombstone_expires_at=$8, " +
        "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=clock_timestamp() " +
        "WHERE tenant_id=$9 AND client_id=$10 AND principal_id=$11 AND operation_id=$12 " +
        "AND idempotency_key=$13 AND request_fingerprint=$14 AND status='in_progress' " +
        "AND lease_token=$15 AND lease_expires_at>clock_timestamp() " +
        `RETURNING ${COLUMNS}`,
        [
          "completed", n, responseHttpStatus, responseBody, responseContentType, responseHeaders,
          respExpires, tombExpires,
          identity.tenantId, identity.clientId, identity.principalId,
          identity.operationId, identity.idempotencyKey, requestFingerprint, leaseToken,
        ],
      );
      if (r.rowCount === 0) throw new LeaseOwnershipLostError("complete");
      return rowToRecord(r.rows[0]);
    });
  }

  async fail(
    identity: IdempotencyIdentity,
    requestFingerprint: string,
    leaseToken: string,
    retryable: boolean = true,
    failureKind: string | null = null,
    failureInfo: unknown = null,
  ): Promise<IdempotencyRecord> {
    if (typeof leaseToken !== "string" || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(leaseToken)) {
      throw new TypeError("fail requires the UUID lease token returned by claim");
    }
    const status = retryable ? "retryable_failure" : "terminal_failure";
    const n = now();
    return this.withClient(async (c) => {
      const r = await c.query(
        `UPDATE genx_idempotency_records SET status=$1, failure_kind=$2, failure_info=$3, ` +
        "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=clock_timestamp() " +
        "WHERE tenant_id=$4 AND client_id=$5 AND principal_id=$6 AND operation_id=$7 " +
        "AND idempotency_key=$8 AND request_fingerprint=$9 AND status='in_progress' " +
        "AND lease_token=$10 AND lease_expires_at>clock_timestamp() " +
        `RETURNING ${COLUMNS}`,
        [
          status, failureKind, failureInfo,
          identity.tenantId, identity.clientId, identity.principalId,
          identity.operationId, identity.idempotencyKey, requestFingerprint, leaseToken,
        ],
      );
      if (r.rowCount === 0) throw new LeaseOwnershipLostError("fail");
      return rowToRecord(r.rows[0]);
    });
  }

  async get(identity: IdempotencyIdentity): Promise<IdempotencyRecord | null> {
    return this.withClient(async (c) => {
      const r = await c.query(
        `SELECT ${COLUMNS} FROM genx_idempotency_records WHERE tenant_id=$1 AND client_id=$2 AND principal_id=$3 AND operation_id=$4 AND idempotency_key=$5`,
        [identity.tenantId, identity.clientId, identity.principalId, identity.operationId, identity.idempotencyKey],
      );
      if (r.rowCount === 0) return null;
      return rowToRecord(r.rows[0]);
    });
  }
}

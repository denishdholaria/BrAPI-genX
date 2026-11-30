# Mission 210 — Idempotency response-expiry and tombstone retention correction

**Status:** bounded, executable store-level correction under accepted D-25.
**Not** a completed authorization or external-effect conformance program.
**Baseline:** `acd8959ca77dc9d073925a73ee23d3d7d497f09b`, the
Mission 209 reviewed branch containing the merged Mission 208 baseline.

## Reproducible defect

The Python and TypeScript PostgreSQL stores tracked
`response_expires_at` and `tombstone_expires_at` independently, but
their cleanup methods **only deleted records when the tombstone expired**.
Before tombstone expiry, the original result body, HTTP (Hypertext
Transfer Protocol) status, content type and response headers stayed in
the database even if `response_expires_at` was in the past. Both
`get` and `claim` returned those fields without withholding. The
Python `response_expired` flag alone was not a response-retention
enforcement mechanism. The accepted D-25 architectural direction
requires distinct response and tombstone retention.

## Scoped fix across both reference runtimes

- Both response mappers withhold expired or tombstoned full-response
  content, status, headers and content type even before cleanup runs.
  Composite identity, fingerprint, expiry timestamps, and lifecycle
  metadata remain available to prevent re-execution.
- Both cleanup methods transactionally transition completed records
  whose response expired but tombstone has not expired to
  `tombstoned`, physically clearing stored full-response fields.
  They then permanently delete expired tombstones.
- Existing `cleanup_expired()` and `cleanupExpired()` return values
  retain their prior meaning: **number of permanently deleted
  identities**, not count of newly scrubbed responses.
- Same-identity replays during tombstone retention preserve the
  `replay` disposition, without disclosing expired data or executing
  again. Conflicting fingerprints still conflict; readback is redacted.
- Non-expired records and their full source response remain unchanged.
  No new wire-level expiry envelope or status code is approved.

## Real persistence tests

`tests/test_idempotency_postgres.py` and
`Scripts/idempotency/store.test.ts` manipulate only an individual
test record in a disposable real PostgreSQL database:

1. Publish a complete original response with nested source data and
   private response headers.
2. Move only that response's expiration timestamp into the past
   while keeping the tombstone live.
3. Demand no content on readback, same-fingerprint replay or
   conflicting fingerprint attempt **before cleanup**.
4. Run cleanup; inspect the actual database row for a `tombstoned`
   identity and `NULL` private response fields.
5. Confirm the tombstone still prevents re-execution, then expire
   that tombstone, delete it, and check identity absence.

The Mission 209 disposable PostgreSQL GitHub Actions workflow
runs both language suites and its eight-process atomic-claim
verification; standard conformance and specification builds remain
mandatory on the branch and merged main.

## Security and compatibility boundaries

This enforces the configured response time-to-live (TTL) in the
**repository-owned storage clients**. It does **not** prove an
authenticated serving layer, fresh replay authorization, organizational
membership, external service persistence, a restarted PostgreSQL
server, accepted business mutations in the same transaction, outbox
delivery or any exactly-once claim. The broader Mission 210 roadmap
scope remains incomplete until the D-22 security policy, external
effects and independent-service evidence are established.

No official BrAPI (Breeding Application Programming Interface) version
2.1 or published GenX wire schema changes. No approval of D-22 is
inferred from D-24/D-25.

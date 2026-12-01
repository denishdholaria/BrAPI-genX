# Mission 213 — Transactional business-effect and outbox recovery evidence

**Status:** Reference-only, non-normative PostgreSQL proof under the
**accepted D-24/D-25 architectural direction**. No D-22 approval, no production
deployment, no independent service certification, and **no universal
exactly-once external effect claim**.

**Reviewed baseline:** `774c71b1bf9abbc079437387127404abae3a67a6`
(Mission 212 merged; all mandatory post-merge checks green).

## Verified gap and relevant authority

Mission 209 demonstrated that multiple reference-client processes can share
durable idempotency claims. Mission 210 corrected response expiry and
tombstone retention. Mission 212 added an illustrative pre-store security
preflight with synthetic authority decisions. None of those checks proves
that a business mutation and its idempotency completion commit atomically,
or that external delivery survives a crash without uncontrolled side effects.

The accepted D-25 contract demands common-store atomic coordination where
available and a documented coordination/recovery mechanism across external
boundaries, while explicitly rejecting a universal exactly-once promise.
The authoritative texts are:
- `Specification/BrAPI-GenX/DECISIONS.md`: accepted D-24/D-25; D-22 deferred.
- `docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md`: transaction,
  recovery, retention and external effect coordination constraints.
- `docs/assessment/BRAPI-GENX-MISSION-209-REAL-POSTGRESQL-MULTIPROCESS-IDEMPOTENCY.md`.
- `docs/assessment/BRAPI-GENX-MISSION-210-IDEMPOTENCY-RESPONSE-RETENTION.md`.
- `docs/assessment/BRAPI-GENX-MISSION-212-REPLAY-ACCESS-PREFLIGHT.md`.

## Reference implementation, intentionally limited to disposable PostgreSQL

The new `migrations/0002_reference_transactional_outbox.sql` declares
**illustrative** `genx_reference_business_effects` and
`genx_reference_outbox` tables. The business table has a unique composite
tenant/client/principal/operation/key identity. The outbox has a stable unique
event identifier and a unique one-to-one relationship with that business
effect. Its lease attempts and delivery acknowledgment are separate from the
idempotency response/tombstone lifecycle. Reference outbox facts deliberately
do not cascade-delete when idempotency tombstones expire.

`src/brapi_genx/reference_outbox.py` contains a **reference integration**
with two separate, testable transaction boundaries:

1. **Business commit:** given an existing active execution lease from the
   current idempotency store, lock its exact identity row using
   `SELECT ... FOR UPDATE`; verify fingerprint, owner and unexpired lease.
   Insert one illustrative business fact; insert its outbox event; and update
   the same idempotency row to a `completed` replay outcome, including
   distinct response and tombstone expiry timestamps, **in one PostgreSQL
   transaction**. A failed insert, stale lease, mismatch or injected exception
   aborts all changes.
2. **Dispatch coordination:** independent workers lease one pending or expired
   outbox item using `FOR UPDATE SKIP LOCKED`; lease attempts increment
   durably and each lease has a unique fencing token. Acknowledgment or
   release succeeds only with the current, unexpired token. An interrupted
   sender leaves an event eligible for another attempt after lease expiry.

These methods **do not send anything to an external service**. A caller may
send the leased payload and then acknowledge its event; if the send succeeds
but acknowledgment is lost, another worker will attempt the **same event**
again. The stable event identifier may be passed to a recipient that
implements its own idempotency, or used for audit and reconciliation. Without
such downstream behavior, repeated external effects remain possible.

## Disposable-database tests and falsifiable outcomes

`tests/test_reference_outbox_postgres.py` exercises actual PostgreSQL,
without deleting other runs' records:

- Fault after writing the business fact: rollback leaves no business fact,
  outbox event or completed idempotency outcome.
- Fault after writing the outbox event: all three writes still roll back.
- Recovery from either fault: retry commits exactly one business fact and
  one outbox event; later same-fingerprint replay returns the stored identity,
  while direct repeated completion is rejected.
- Expired execution lease reclaimed by a second worker: the previous owner
  cannot publish, even using the original fingerprint.
- Two competing completion calls on the same owner/identity: database row
  locking and state transition allow one to commit, not two.
- Wrong fingerprint: business and outbox remain absent.
- Dispatch concurrency/fencing: a live leased event is not handed to another
  worker; wrong and stale tokens cannot acknowledge; release allows another
  leased attempt; delivered events do not requeue.
- Ambiguous send outcome: simulate a successful downstream send followed by
  a crash before acknowledgment. A subsequent lease replays the same event
  identity; the test proves **two delivery attempts** and one deduplication
  key, not an exactly-once delivery guarantee.
- Expired/deleted idempotency tombstone: the already committed business fact
  and outbox audit remain durable independently.
- Same key in independently scoped namespaces: separate business facts and
  outbox events.

The dedicated hosted PostgreSQL workflow runs these tests in an ephemeral
PostgreSQL 16 service alongside all previous store, multiprocess and
TypeScript suites. The evidence is from **project-owned reference code**,
not from independent vendor systems, an authenticated service, a broker,
or a production deployment.

## Known limitations and follow-on obligations

- **Direct raw-store bypass:** `PostgresIdempotencyStore.complete()` is a
  separate, non-transactional update method and remains callable directly.
  Production integration must make one coordinated, authorized write path
  authoritative. These changes do not prove authorization, tenant membership
  or object-level decisions; D-22 remains undecided.
- **Mock business operation:** The reference mutation writes a JSON document
  into its own dedicated table. It is not a scientific operation, seed-bank
  transfer or externally visible effect.
- **Transport is not implemented:** No remote service, network delivery,
  broker acknowledgment, authentication for dispatch workers, downstream
  deduplication persistence, reconciliation, compensation, poison-message
  policy or long-running fault-injection campaign is implemented.
- **Commit and retention edge cases:** A caller may die after the database
  commits but before receiving its response; the retained idempotency row
  permits replay while it remains live. Expiry and key reuse must obey each
  operation's published retention window, and the outbox cannot guarantee
  lifetime uniqueness outside that window.
- **No universal exactly-once:** At-least-once send attempts and stable
  downstream deduplication are separate concerns. The tests explicitly show
  repeat attempts after an ambiguous send.
- **No normative changes:** No released Breeding Application Programming
  Interface version 2.1 files, published GenX schemas, conformance probes,
  scientific domain contracts or D-21/D-22/D-23 decisions change.

## Verification gate

```sh
python -m pytest tests/test_reference_outbox_postgres.py -q
```

The test requires both `GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED=1` and an
explicit `GENX_IDEMPOTENCY_DSN` (Data Source Name). Never point this test at
a production or shared database. Merge only after real PostgreSQL, static,
live, independent differential and specification-generation workflows are
green at the final reviewed head; verify again after merge.

**Recommended next slice:** service-owned write-path integration and an
independent receiver with persistent deduplication and fault-injected
acknowledgment/reconciliation evidence, after required D-22 policy review.

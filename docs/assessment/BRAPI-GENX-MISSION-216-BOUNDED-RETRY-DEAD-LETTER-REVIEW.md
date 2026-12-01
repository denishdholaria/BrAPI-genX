# Mission 216 — Bounded retries, dead-letter quarantine and operator reconciliation

**Status:** Reference-only executable evidence, **not** a production dispatcher,
an authorized operator console, a normative interoperability contract, or a
security certification.

**Baseline:** `fe048f47ec570b8308feba8844f3520341f72c8f`
(Mission 215 merged, all six post-merge checks passed).

**Accepted guidance:** D-24 and D-25. **Deferred:** D-22 security boundary,
D-21 and D-23 decisions. No security policy is ratified by this experiment.

## Gap established

Mission 215 used two separate PostgreSQL 16 services for sender and receiver
and demonstrated socket failures, lost acknowledgments, durable recipient
deduplication and successful manual test retry. The reference dispatcher still
had unbounded expired-lease retry behavior and no retry budget, scheduled
backoff, terminal quarantine or durable operator reconciliation audit. Under a
prolonged receiver outage or deterministic payload rejection, repeated
delivery could continue without an explicit escalation boundary.

## Bounded reference implementation

`migrations/0004_reference_outbox_recovery.sql` extends **only the synthetic
sender outbox table** with `retry_after`, `last_failure_code`,
`quarantined_at` and states `retry_wait` and `dead_letter`. It adds
`genx_reference_recovery_reviews` as an append-only synthetic operator
review ledger; audit records reference the original outbox event, and neither
the payload nor raw exception/credential strings are copied into that audit.
All existing business facts, idempotency outcomes and recipient effects remain
distinct and unchanged. The migration is not a proposed production schema.

`src/brapi_genx/reference_recovery.py` is an **optional** replacement for
the Mission 213 reference lease/dispatch path. It does not alter or remove the
raw `ReferenceOutboxCoordinator` methods, so real integration must still
prevent bypassing the coordinated path. Tests instantiate it only with an
already verified, explicitly isolated sender `ReferenceOutboxCoordinator`.

### Durable state and fencing

- A reference worker may claim a `pending` record, a `retry_wait` record
  whose backoff has elapsed, or an expired `leased` record—but only if the
  persistent `attempts` count remains below the configured maximum.
- Maximum attempts are bounded to **1–10** (the example uses **3**).
  Backoff is exponential from a fixed 1–60-second base and capped at
  **60 seconds**, using the database clock. Tests advance only synthetic
  retry/lease timestamps; production wall-clock behavior is not accelerated.
- All dispatch leases use new fencing tokens and PostgreSQL
  `FOR UPDATE SKIP LOCKED`. A stale or expired token cannot register
  a failure, release, acknowledge or update a new owner's lease.
- A transient outage or ambiguous delivery creates `retry_wait` while
  budget remains. An explicit permanent rejection or inconsistent receipt
  is quarantined immediately, without further automatic delivery.
- A failed final attempt creates `dead_letter`; an **expired final in-flight
  lease** is also quarantined instead of being tried a fourth time. That
  final timed-out attempt is an *unknown effect*, not proof of non-delivery.
- Only enumerated error categories enter durable storage:
  `receiver_unavailable`, `ambiguous_delivery`, `permanent_rejection`,
  `inconsistent_receipt`, and `attempts_exhausted`. Response bodies,
  raw receiver payloads and exception strings are not stored as errors.
- Quarantined events **retain their original event identifier, payload,
  business fact and idempotency result**. They are not dropped, marked
  delivered, or replayed automatically by this reference path.

### Manual reconciliation is intentionally fail-closed

`operator_review` requires an externally supplied **fresh explicit
boolean-True approval callback** before any sender-store query; this is
synthetic authority, **not** proof of actual operator identity, tenant
membership, permission scope or receiver trust. The reviewer must separately
supply a receiver-observation callback bound to the original event identity.

A receiver observation of `unknown` or `inconsistent` leaves the event
quarantined and appends a bounded `held` review. `missing` or `applied`
permits an **audited requeue**, resetting the retry budget and acquiring a
new dispatch lease on the next attempt. **Even an applied receipt never
causes immediate delivery acknowledgment**: the sender must send or redeliver
and observe a successful receiver acknowledgment before the outbox may become
`delivered`. A stale event or competing operator review fails the
quarantine-state compare-and-set and does not create an extra requeue audit.
The recorded actor is an opaque synthetic universally unique identifier
(UUID); no personal notes or external secrets enter the audit.

## Falsifiable evidence

`tests/test_reference_recovery_postgres.py` executes against the two
separate disposable PostgreSQL 16 services from Mission 215:

| Experiment | Required observation |
|---|---|
| Three prolonged receiver-unavailable attempts | Two gated backoffs, then a retained dead-letter record; no fourth automatic attempt |
| Immediate deterministic/permanent rejection | Dead-letter on the first attempt; no recipient side effect |
| Final in-flight lease expires | Quarantined as unknown; fenced stale workers cannot write |
| Six concurrent reference claimants | Exactly one receives a live event lease |
| Wrong or previously released lease token | No failure transition or acknowledgment |
| Receiver process unavailable over loopback socket | No implicit sender acknowledgment; quarantine at budget |
| Operator review after outage, independent receipt missing | Requeue with synthetic audit; fresh receiver send and acknowledgment complete delivery |
| Rejected approval or truthy non-boolean approval | No review callback invocation, sender read or audit mutation |
| Receipt unknown/inconsistent | Hold quarantine and record reason; no automatic retry |
| Recipient already applied effect but prior ack lost | Review requeues only; duplicate receipt after redelivery completes; recipient still has one effect |

The real-database workflow requires the new suite alongside previous
Missions 209–215. Static conformance guards prevent removing source/test
watch paths or silently bypassing the database test command. Tests remove
only generated identities and dependent synthetic operator-audit records.

## Explicit limits and deferred work

- **Not production-grade:** There is no always-running scheduled worker,
  timeout/poison-message operational service, legitimate operator console,
  external authorization integration, provider-independent transport,
  independent receiver vendor, service-level alerting or maintenance runbook.
- **No universal exactly-once delivery:** Expired/ambiguous sends might already
  have reached the receiver. The tested receiver deduplicates by durable
  source/event identity within its retention horizon; outgoing sends can
  still occur more than once. Manual requeue may permit additional
  *explicitly operator-reviewed* attempts.
- **No ratified retry policy:** Three attempts and the bounded exponential
  backoff here are **test choices**, not universally appropriate normative
  limits. Operation-specific budgets, error classification and retention
  need explicit domain/governance decisions before deployment.
- **No security assurance:** An arbitrary permissive synthetic callback
  cannot stand in for trusted identity and authorization. D-22 remains
  deferred; all tests rely on disposable database opt-in and a local
  loopback-only receiver challenge.
- **No shared database atomicity across services:** The sender and receiver
  remain separate systems; acknowledgment is not distributed transaction
  commit. The sender's status can remain unresolved after the receiver
  applied an event.
- **No normative schema or conformance changes:** Released Breeding
  Application Programming Interface version 2.1 files, published GenX
  operations, module registry, probe totals and deferred decisions remain
  unchanged.

## Verification gate

```sh
# Run only with both disposable sender/receiver PostgreSQL services:
python -m pytest tests/test_reference_recovery_postgres.py -q
python Scripts/test_outbox_workflow_scope.py
```

Review the exact pull-request head; require full real database, static,
live-reference, independent-runtime differential and specification generation
success before merge. Confirm checks on the merged main commit.

**Recommended next bounded slice:** a poison-message and receipt-conflict
runbook and independently reviewable audit snapshot, without assuming D-22
has been resolved. No deployed operator authority or security policy is
approved by Mission 216.

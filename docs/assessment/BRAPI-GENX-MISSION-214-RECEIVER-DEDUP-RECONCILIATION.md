# Mission 214 — Independent-process receiver with durable deduplication and reconciliation

**Status:** Non-normative reference verification only. **D-24 and D-25**
are accepted architectural direction; **D-22 security policy, D-21 and
D-23 capability decisions remain deferred**. This does not claim an
authenticated transport endpoint, cross-organization interoperability
certification, or universally exactly-once external effects.

**Baseline:** `2a5903bd6087cc8190defc869aac76f5c693dc30`
(Mission 213 merged; six post-merge checks passed).

## Gap between Missions 213 and 214

Mission 213 commits a synthetic business fact, an outbox entry, and the
idempotency completion within one authoritative PostgreSQL transaction.
It then leases an event and supplies a stable identifier for downstream
deduplication. Its delivery tests intentionally simulate rather than execute
an independently running receiver. They cannot demonstrate a recipient-side
durable inbox, crash/restart readback, sender/receiver state divergence,
recipient ledger conflict rejection or competing receiver processes.

## Reference receiver implementation and boundaries

`migrations/0003_reference_receiver_inbox.sql` introduces **separate**,
experimental receiver tables:

- `genx_reference_receiver_inbox` owns the composite
  `(source_id, event_id)` key and immutable delivery payload.
- `genx_reference_receiver_effects` owns a unique applied business effect
  on that same composite key and references its inbox receipt.

`Scripts/reference_receiver.py` is a **standalone interpreter program**,
not an import of `brapi_genx` sender/storage modules and not an internet
service. It accepts an explicitly scoped source identity, an event identifier
and a JSON (JavaScript Object Notation) document under a disposable-database
opt-in. The receiver independently issues PostgreSQL statements; it does not
query the sender outbox to decide whether it has already applied an effect.

Every delivery operates in a single receiver-side database transaction:
a unique inbox claim and illustrative effect commit atomically. A duplicate
matching `(source_id, event_id, payload)` reports `duplicate`, while the
same source/event with changed payload rejects the attempted replay. A
receipt that exists without a matching effect is treated as an inconsistency
requiring reconciliation, **never as a successful acknowledgment**. The
receiver uses a separate read-only `receipt` command returning only
`missing` or `applied` (or an inconsistency failure); it does not
return raw payloads.

The `--fault after_inbox` mode aborts before transaction commit, testing
that neither the inbox nor the effect survives. The
`--fault after_commit_before_reply` mode exits abruptly **after** the
receiver transaction commits and **before** printing a success response.
The sender observes an unknown outcome and must not mark the outbox as
delivered based on that failed process exit.

The sender and recipient are separate Python operating-system processes
using distinct logical table ownership, but they currently share one
**disposable PostgreSQL 16 instance**. They do not represent independently
administered services or distributed databases. D-22 authentication,
sender attestation, worker authorization, network transport and object
access rules have not been selected or implemented.

## Executable evidence

`tests/test_reference_receiver_postgres.py` launches fresh independent
receiver interpreters with `subprocess`; its Python test process uses the
Mission 213 sender/outbox coordinator and scoped database inspections.
Only tests can inject expiry dates to simulate elapsed lease periods.

| Experiment | Expected evidence |
|---|---|
| Receiver commits then dies before reply | Receiver receipt says applied but sender lease remains unresolved |
| Sender redelivers after lease expiry | New fencing token and second attempt; receiver returns duplicate; exactly one applied effect |
| Sender reconciles on receiver receipt and retry | Sender transitions to delivered only after a new successful acknowledgment; both ledgers report the event |
| Receiver crashes after inbox insert | Database rollback leaves zero inbox and effect rows; clean retry applies once |
| Six independent receiver processes race | One applied outcome and five duplicates; one durable effect |
| Same source/event, changed payload | Conflict rejected; no additional effect or receipt mutation |
| Same event identifier from another source | Independent composite namespace; no accidental cross-source deduplication |
| Orphan inbox receipt without business effect | No positive acknowledgment; explicit inconsistent state |
| Invalid or malformed JSON, duplicate keys, non-finite tokens | Delivery rejected without receiver mutation |
| Missing isolated database opt-in and malformed source identity | Fail-closed invocation |

The hosted `.github/workflows/genx-persistent-idempotency.yml` runs these
tests on ephemeral PostgreSQL 16, alongside Missions 209–213 and the
TypeScript shared-store tests. `Scripts/test_outbox_workflow_scope.py` and
the static conformance workflow watch the new source, migration and tests;
dropping required test execution or watched paths fails the guards.

## Critical negative guarantees and residual risks

- **Not exactly-once sending:** The sender makes two delivery attempts in
  the acknowledgment-loss scenario. The receiver applies one effect
  because its durable ledger detects replay within its retention lifetime.
  That evidence is not a global exactly-once claim.
- **Not a real third-party receiver:** The program is independently executed
  but project-owned; it uses the same disposable database service for tests.
  Network partitions, broker behavior, connection credentials for separately
  administered principals, geographic failure domains and independent
  service implementation conformance remain untested.
- **No real business operation:** Receiver effects are reference JSON records,
  not seed-bank shipments, money transfers, laboratory analyses or scientific
  domain changes.
- **No public receipt API or authentication:** The `receipt` action is a
  local testing/reconciliation command. It must not be deployed as an
  unauthenticated endpoint; D-22 remains open.
- **No finite retention policy approved:** The reference receiver never
  automatically purges inbox/effect rows. Production deduplication horizons,
  audit retention, key reuse and source identity provenance require explicit
  operation-specific policy.
- **No autonomous reconciliation daemon:** The harness demonstrates durable
  sender/receiver state comparison and correct retry behavior under an
  ambiguous acknowledgment. It does not automatically scan, repair,
  compensate, or dispatch events in a real deployment.
- **Separate direct-write bypasses remain:** Existing raw stores, sender
  coordinator, and this receiver are independent reference pieces, not an
  integrated production gateway with mandatory authorization.
- **JSONB equality is local structured-data comparison**, not an adoption
  of the GenX JCS (JSON Canonicalization Scheme) or a general payload digest
  standard. It can differ from byte-level equivalence.

No published operation schemas, conformance probe counts, BrAPI 2.1
contracts or deferred decisions are modified.

## Verification commands and acceptance

```sh
# Run only with explicit disposable PostgreSQL 16 environment variables
python -m pytest tests/test_reference_receiver_postgres.py -q
python Scripts/test_outbox_workflow_scope.py
```

Never use production/shared database credentials. Tests remove only
randomly generated source-scoped receiver rows and sender identities.
Evidence must include final-head hosted static/live/differential/schema
generation and PostgreSQL checks plus merged-main verification.

**Recommended Mission 215:** independently administered receiver with a
separate database/fault domain, authenticated and authorized delivery
integration after D-22 review, and reconciliation policy for degraded or
poison-message states. That remains a proposed future scope—not proven
by Mission 214.

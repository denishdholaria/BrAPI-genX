# Mission 209 — Durable idempotency across real database and processes

**Status:** executable, project-owned storage/process evidence; **NOT** an
external independent Breeding Application Programming Interface (BrAPI) GenX
service conformance certificate.

**Baseline:** `418f7d088095195e61816e3c523d69dbeebf8101` (Missions 206 and 207 merged). This mission
can run independently of Mission 208's undecided D-22 security policy.

## Verified gap in pre-existing coverage

`src/brapi_genx/idempotency.py` and
`Scripts/idempotency/store.ts` implement a shared PostgreSQL
(Persistent Structured Query Language relational database) state schema.
Existing `tests/test_idempotency_postgres.py` checks claims and
fingerprints, including two **threads**, but does not exercise simultaneously
started **operating-system processes**, post-exit application process
readback, or competing cross-process fingerprint claims. Its default
database configuration assumes a local service and was not a mandatory
hosted conformance step.

The prior Phase-5 assessment's claim that state is authoritative should
not be confused with independent API (Application Programming Interface)
implementation, current authentication or a production restart drill.

## New executable proof

`Scripts/verify_idempotency_multiprocess.py` runs against a real
disposable PostgreSQL 16 instance. It uses only the repository-owned
Python reference store. Eight independent Python processes synchronize
on a release barrier and claim the same composite key. Exactly one must
acquire it, while the others see an active lease. A different process
commits a complete original response. A newly launched interpreter
must read back that complete response and correctly distinguish
a same-fingerprint replay from a conflicting fingerprint.

A second barrier tests two distinct request fingerprints on the same
key: one acquired, one rejected. Five persisted responses sharing the
same key but differing in tenant, authenticated client, effective
principal or stable operation identity must remain disjoint. A
terminated worker with a short lease is replaced: a second process
cannot steal the live lease but can reclaim it after expiration.
Raw structured-query counts independently verify **one** row per
same-identity key and **five** isolated namespace rows.

`Scripts/test_idempotency_multiprocess_contract.py` tests the
runner's disposable-database opt-in, identity construction and strict
disposition assertions **without connecting to any database**.

The new `.github/workflows/genx-persistent-idempotency.yml` creates
a disposable PostgreSQL 16 GitHub Actions service and runs the
pre-existing persistent-store suite plus the independent process
evidence. Its green result is a real database/process test, not a
synthetic mock or an independently implemented GenX server.

## Safety and environmental separation

Both `--disposable-db` and
`GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED=1`, plus an explicit
`GENX_IDEMPOTENCY_DSN` (Data Source Name), are required. The runner
does not call a database-wide purge. It cleans up only test-generated
keys under a unique run-specific prefix. Never run the harness against
a production database. The workflow uses its own ephemeral database,
not one owned by BijMantra or a user deployment.

## Limits and acceptance

This proves only a real shared PostgreSQL database and separate
**reference-client processes**, with an application interpreter
restarted by starting a new process. It does **not** restart PostgreSQL
itself, verify authentication or authorize another principal, exercise
a different GenX API implementation, establish transaction atomicity
of application mutations alongside idempotency records, or validate
external effects.

D-24 and D-25 approved architectural direction remains unchanged;
D-22 remains open. Mission 210 must separately address replay
authorization and external effect coordination without assuming
these database tests establish any security property.

**Release gate:** mandatory new PostgreSQL workflow, complete existing
conformance and specification-generation workflows on the reviewed
pull-request head, plus re-verification on merged `main`.

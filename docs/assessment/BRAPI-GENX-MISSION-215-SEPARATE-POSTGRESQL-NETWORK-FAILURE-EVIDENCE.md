# Mission 215 — Separate PostgreSQL sender/receiver and network-failure reconciliation

**Status:** Executable, strictly test-only, non-normative reference evidence.
**Baseline:** `a0419fb24c402526f9b164ccc6d355573aa71dee`;
Mission 214 merged and all six post-merge checks passed.

**Authority:** D-24 and D-25 accepted; **D-22 remains deferred**.
Nothing here selects an authentication provider, delegated principal policy,
operation permission scopes, or cross-organization trust contract.

## Verified pre-existing gap

Mission 214 executed a durable receiver in its own interpreter and isolated
its inbox/effect tables from the sender, but **both used one disposable
PostgreSQL database** and receiver interaction was by locally launched
command-line processes. This did not exercise separate database failure
domains or actual socket errors across a sender/receiver transport boundary.

## Changes and evidence

1. **Two disposable PostgreSQL 16 instances.** The hosted workflow now starts
   a *sender* service at 127.0.0.1:5432 and a physically separate *receiver*
   service at 127.0.0.1:5433 with distinct database names and credentials.
   The receiver requires `GENX_RECEIVER_TEST_DATABASE_ISOLATED=1` and a
   nonempty `GENX_RECEIVER_DSN` (Data Source Name); there is no fallback to
   the sender `GENX_IDEMPOTENCY_DSN`. Initialization rejects identical
   sender/receiver host-port combinations. The sender outbox and recipient
   inbox have no cross-service foreign key, distributed transaction or
   shared tables. The existing receiver tests now use the independent service
   and confirm the sender's idempotency tables are absent in the receiver
   database, and the receiver's inbox tables are absent from the sender.
2. **Loopback-only reference transport.** The new
   `Scripts/reference_receiver_http.py` starts a short-lived
   Hypertext Transfer Protocol (HTTP) server bound only to 127.0.0.1
   on an ephemeral port. A random, per-process test challenge rejects
   unauthorized local probes; it is **not a real identity provider,
   credential validation system or D-22 authorization policy**.
   The program refuses to bind unless the dual disposable-database
   constraints and the test challenge are present. Only POST
   `/deliver` and `/receipt` exist in this *test harness*; these
   are **not proposed GenX production routes**.
3. **Controlled fault injection.**
   `drop_before_commit` destroys the connection before the receiver
   writes; `after_commit_before_reply` kills its process after the
   receiver has committed but before the sender gets an HTTP response.
   The independently running receiver process persists its unique inbox
   and applied effect across its restart because the receiver PostgreSQL
   service is separate from the transport process.
4. **Reconciliation and negative assertions.**
   `tests/test_reference_receiver_http_postgres.py` demonstrates
   an unresolved sender lease after transport failure, a missing
   receipt when a connection is dropped pre-commit, an applied receipt
   after the receiver committed but lost its acknowledgment, durable
   redelivery returning `duplicate`, a new sender lease token fencing
   the old worker, and a single receiver effect after two delivery attempts.
   Additional cases verify connection refused during receiver downtime,
   a denied test challenge, changed-payload conflict, and a deliberately
   inconsistent receiver receipt that is never reported as success.
5. **Workflow and regression gates.** The database workflow runs both
   previously introduced independent-process receiver tests and the new
   socket-failure suite against separate PostgreSQL service containers.
   The static workflow watches their source and migration dependencies.
   `Scripts/test_outbox_workflow_scope.py` now fails when the separate
   receiver service, distinct Data Source Name, receiver evidence test
   command or source file triggers are omitted.

The verification uses actual PostgreSQL and real loopback socket
connections, but **the two services are hosted by one GitHub Actions job**:
they are separate container/database processes, not independently
administered production organizations or geographic fault domains.

## What has not been established

- **Not an authenticated deployment:** The HTTP test challenge provides
  only disposable local-run fencing. It does not define transport
  authentication, authorization, tenant mapping, claims verification,
  delegated authority, replay-resource permissions, or D-22 policy.
- **Not an independent third-party implementation:** Both sender and
  receiver are still project-owned reference clients. PostgreSQL services
  share the same ephemeral runner host.
- **Not universal exactly-once delivery:** The sender can transmit twice
  when an acknowledgment is lost. One receiver effect follows only from
  the receiver's durable deduplication key within its retained lifetime.
- **No network partition controller:** This suite injects socket close,
  process loss and connection refusal on a loopback HTTP connection. It
  does not claim arbitrary partial partitions, wide-area latency,
  intermediate proxies, transport layer security, or remote-service
  interoperability.
- **No production reconciliation worker:** The tests explicitly compare
  and retry sender/receiver states. They do not continuously repair
  mismatches, enforce a poison-message threshold, provide dead-letter
  retention, or define compensation for external side effects.
- **No finite retention policy:** Receiver inbox/effect rows remain
  durable for the lifetime of the disposable database. Operation-specific
  deduplication retention, archival and key reuse remain undecided.
- **No normative contract change:** Official BrAPI version 2.1 files,
  GenX published schemas, operation catalogues, conformance probe counts
  and decisions D-21/D-22/D-23 are unchanged.

## Required verification

```sh
# Executed in GitHub Actions with two disposable PostgreSQL 16 services:
python -m pytest tests/test_reference_receiver_postgres.py -q
python -m pytest tests/test_reference_receiver_http_postgres.py -q
python Scripts/test_outbox_workflow_scope.py
```

All checks are required at the exact reviewed pull-request head before merge,
followed by merged-main verification. No production or shared database should
ever be used to run these fault-injection tests.

**Proposed follow-up:** formalize a D-22-compatible trust policy, independently
administered receiver contract and operational reconciliation/dead-letter
policy under maintainer decision authority. These are not automatically
approved by this reference evidence.

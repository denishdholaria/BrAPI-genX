# Mission 217 — Poison-message handling and content-bound reference receipt evidence

**Scope:** Non-normative, disposable reference-only experiment.
**Baseline:** `7202cdda867056aeb5ed86e658fb2aed6bd8484c` (Mission 216
merged; all six post-merge checks green). **D-24/D-25 accepted, D-22
deferred**. No specification, released operation, official BrAPI 2.1
definition, conformance count or security decision changes.

## Motivation and preserved boundaries

Mission 216 proved bounded retries, dead-letter quarantine and audited
manual requeue against separate sender/receiver PostgreSQL instances.
Its optional `operator_review` callback only received a coarse receiver
state (`applied`, `missing`, `inconsistent`, `unknown`), so there
was no evidence that the claim corresponded to the sender's original
source, stable event identifier or payload. The existing Mission 216
review API remains callable; Mission 217 adds an **optional stricter
reference path**, not a global enforcement guarantee.

## New evidence boundary

- The standalone receiver program
  (`Scripts/reference_receiver.py`) now supports read-only
  `receipt_evidence` for a specified source/event namespace, returning
  the exact source identifier, exact event identifier, state, and a
  **local SHA-256 (Secure Hash Algorithm 256-bit) content digest** of the
  already-committed receiver payload when the receiver's inbox and
  synthetic effect agree. It **never** returns the raw payload.
- The existing ephemeral loopback-only bridge
  (`Scripts/reference_receiver_http.py`) adds POST `/evidence`,
  still guarded by its **synthetic disposable test challenge**. This
  is **not** a published GenX route, secure receipt endpoint, third-party
  attestation or an approved implementation of D-22.
- New `ReferenceReceiptEvidence.operator_review_verified` checks a
  fresh synthetic approval callback (must return exact `True`)
  before reading the sender database or observing receiver evidence.
  A receiver's claim is compared with the original sender event under
  `SELECT ... FOR UPDATE` and classified as `matched`, `missing`,
  `conflict`, `inconsistent` or `unverifiable`. A conflicting
  source/event/digest, orphan receiver inbox or malformed/unknown
  receipt **cannot leave dead-letter state**. A matched applied claim
  or exactly scoped missing claim only allows an **audited requeue**;
  delivery still requires a fresh current-lease receiver acknowledgment.
  A wrong or stale quarantine state cannot create a requeue audit.
- `migrations/0005_reference_receipt_evidence.sql` creates a
  synthetic *child evidence record* for each new stricter review, with
  source ID, sender digest, safe observed digest, and verification
  classification. Each new review and its evidence are committed in the
  **same sender PostgreSQL transaction**. The table stores neither
  raw payload nor original receiver response, network credentials,
  exceptions or secret tokens. Original sender facts and recipient
  effects remain untouched.
- `Scripts/reference_recovery_audit.py` can export one event's
  current sender state, failure category, bounded reviewer identifiers,
  review timestamps and evidence classifications from a fresh
  independent interpreter. It produces deterministic structured JSON
  (JavaScript Object Notation), containing a checksum. An optional
  **independently retained** checksum may be supplied to verify whether
  the current snapshot changed. The export deliberately identifies
  previous Mission 216 reviews as `legacy_unverified`.

**Important limitation:** Both sender and receiver calculate a digest of
a local sorted-key JSON representation; this is not the adopted JSON
Canonicalization Scheme implementation, semantic fingerprint, message
signature, timestamped remote attestation, or a protected hash chain.
A matching unkeyed digest checks content consistency but does not
authenticate the receiver. If the same adversary can forge the receiver
claim and content, the comparison cannot defeat that adversary.
A self-checksum cannot detect an attacker who alters both the record
and its digest. Independently administered keys, evidence provenance,
identity, permissions and retention are subject to further governance.

## Host-verified acceptance targets

`tests/test_reference_receipt_evidence_postgres.py` runs on the same
two disposable PostgreSQL 16 service containers established by Mission
215 and exercises the live loopback test bridge:

| Experiment | Required observable result |
|---|---|
| Correct scoped applied receipt/digest | Audited requeue only; receiver effect stays unique after duplicate delivery and new acknowledgment |
| Correct scoped missing receipt | Requeue without direct delivery acknowledgment; fresh send applies once |
| Wrong payload digest | Conflict classification, quarantine retained |
| Wrong source identifier or event identifier | Conflict classification, quarantine retained |
| False missing with a non-null digest | Conflict classification, quarantine retained |
| Missing digest, malformed, unexpected or unavailable claim | Unverifiable classification; no requeue |
| Incomplete inbox without matching receiver effect | Inconsistent classification; no requeue |
| Unauthorized operator or truthy non-boolean approval | No receiver evidence read, review or sender mutation |
| Four competing reviews of one quarantined event | One successful requeue and one evidence record; others fail closed |
| Independent read-only export from a separate interpreter | Identical snapshot/digest when no state changes; single event scope |
| Modified snapshot or incorrect retained checksum | Local structural/digest verification fails |
| Legacy receipt review without evidence | Clearly identified as unverified, not retroactively certified |
| Disabled disposable sender opt-in | Export refused |

Static workflow guards and real PostgreSQL workflow source triggers
make the new tests mandatory for modified evidence files. No external
network endpoint or production database is used.

## Operational handoff and decisions

The runbook at
`docs/operations/BRAPI-GENX-REFERENCE-POISON-MESSAGE-RUNBOOK.md` covers
triage, stop conditions, preservation of synthetic evidence, receipt
classification, human escalation, requeue prerequisites and post-retry
confirmation. It is a **reference troubleshooting guide**, not
an authorization or security-policy ratification.

**Deferred:** Who may approve requeue, which trust authority signs
recipient evidence, how external source IDs map to tenants and
principals, receiver freshness/expiry guarantees, long-term audit
immutability, message deduplication retention, actual poison-message
classification, independent operators and service-level response
objectives. D-22 remains unresolved. A future mission must not use
this experiment to imply those decisions have been made.

**Required gate:** 9-of-9 premerge hosted checks (two static, two
differential, two live, the real PostgreSQL dual-service suite,
generation and repository check) on the *exact final reviewed head*;
then six successful post-merge jobs on main, confirmation of main tip
and zero open pull requests.

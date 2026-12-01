# Reference poison-message response and recovery-evidence runbook

**Mission 217 — NON-PRODUCTION guidance.** This document describes safe
experimentation with the GenX reference outbox, reference receiver and
operator-review fixtures on two *disposable* PostgreSQL 16 services. It is
not an incident-response authorization policy or an approved production
playbook. D-22 remains deferred; do not deploy the synthetic review callback,
test-only HTTP (Hypertext Transfer Protocol) receiver, disposable challenge
token, or database management commands in an actual service.

## Purpose, scope and trust boundaries

A **poison message** is an event that repeatedly fails delivery for a
deterministic reason (such as a permanently rejected payload or a conflicting
receiver receipt), or whose downstream effect cannot be reliably determined.
Automatic retries cannot resolve all such cases. An application must not
silently discard the event, mark it delivered, or replay it indefinitely.

The reference sender stores the authoritative event identifier and payload in
its outbox. The reference receiver has a separately hosted PostgreSQL
database with an inbox and independently committed synthetic effect.
Sending a message, receiving a message, and acknowledging it are three
separate steps. No cross-service transaction exists.

Mission 217 adds a scoped test-only `/evidence` receiver readback that
identifies the source, event and its applied payload's SHA-256 (Secure Hash
Algorithm 256-bit) digest. This is an **unkeyed comparison value**,
not an authenticated signature or remote attestation. The sender's
verification classifies mismatched claims conservatively but does **not**
prove the recipient is who it claims to be. Real trust, authorization,
tenant-to-source mapping, authentication and retention must be settled under
D-22 and subsequent governance before production use.

## Triage and disposition matrix

| Condition | Test-only automatic handling | Manual-review outcome |
|---|---|---|
| Temporary receiver outage | Bounded backoff; quarantine when budget exhausted | Hold if no independently inspectable receipt; requeue only after a fresh scoped claim of missing/applied |
| Final in-flight attempt expired | Quarantine as **unknown**; never issue an unbudgeted fourth attempt | Investigate receiver effects before any approved requeue |
| Explicit permanent rejection | Immediate dead-letter quarantine | Resolve scientific/contract cause; do not change the payload silently |
| Applied receipt with matching source, event and payload digest | No automatic reversal of prior quarantine | Audited requeue; fresh delivery yields a duplicate acknowledgment |
| Missing receipt for the requested source and event, no digest | No direct acknowledgment | Audited requeue only under the synthetic reference approval path; a missing claim does not prove delivery failed in reality |
| Applied receipt with different source/event/digest | **Conflict**; do not accept acknowledgment | Hold; escalate to evidence integrity and interoperability review |
| Inconsistent receiver inbox without matching effect | **Inconsistent**; never treat it as applied | Hold; investigate incomplete receiver state |
| Unverifiable, malformed, unknown, or unavailable receipt | **Unverifiable**; do not assume either applied or missing | Hold; obtain an independently reviewed claim |
| Missing/denied approval | No sender read, receiver callback or audit mutation | Remain quarantined; do not use a permissive callback to bypass policy |
| Concurrent operator reviews | Sender row is serialized with `FOR UPDATE` | Only one transition from dead-letter to pending; others fail closed |

## Controlled laboratory procedure

1. **Confirm environment is disposable.** Both
   `GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED=1` and
   `GENX_RECEIVER_TEST_DATABASE_ISOLATED=1` must be set with separate
   sender and receiver Data Source Names. These test flags are guardrails,
   not authentication. Never point at a shared or production database.
2. **Stop unreviewed retries in the bounded reference path.**
   Inspect the event's state and failure category. A
   `dead_letter` state retains the original payload, synthetic business
   effect and idempotency evidence; it is not permission to delete or
   manually update those rows.
3. **Capture a narrowly scoped, read-only snapshot.** For example:
   ```sh
   python Scripts/reference_recovery_audit.py --event-id "$EVENT_ID"
   ```
   The exporter accepts exactly one event's UUID (Universally Unique
   Identifier), returns a deterministic JSON (JavaScript Object Notation)
   record, and omits raw payload, connection strings, receiver credentials
   and exception text. Store the snapshot and its `sha256` checksum
   **outside** the tested database, under separately controlled access.
4. **Inspect the receiver independently.** In the disposable harness,
   send the scope-matched source and event identifiers to `/evidence`
   with the ephemeral local test challenge. Check receipt state,
   `source_id`, `event_id` and `payload_digest`. A digest mismatch,
   different identity, unexpected format, missing evidence, or orphan
   receiver inbox is never a positive acknowledgment. Do not infer that
   a receiver-provided digest is an authenticated signature.
5. **Record the decision without payload disclosure.** The
   `ReferenceReceiptEvidence.operator_review_verified` test adapter
   requires a fresh exact-True approval callback **before any database
   read**. It compares the provided receiver claim against the durable
   sender event inside a transaction and atomically writes a review row
   and its evidence classification. This callback is synthetic. In a
   real system, reviewer authentication/authorization and evidence
   provenance must be independently approved.
6. **For conflicts or unverifiable evidence, hold.** The outbox remains
   quarantined. Escalate to the actual operator, repository maintainer or
   incident authority. Preserve source identity, event key, bounded
   failure category, review timestamps and independently retained audit
   snapshots. Never rewrite a conflicting receiver payload or force
   `delivered` merely to clear the queue.
7. **For a reviewed applied/missing claim, requeue cautiously.**
   The reference adapter may transition the event to `pending`, with a
   fresh retry budget. It **does not** mark it delivered. Only a fresh
   receiver delivery/duplicate acknowledgment, under a current fenced
   lease, may close the sender outbox.
8. **Verify closure.** Check the receiver's durable effect count and
   the sender's `delivered` record separately. Export the event's
   snapshot again and compare it with any previously retained checksum.
   A changed checksum can indicate the state legitimately progressed or
   the evidence was edited; the comparison requires contextual review.

To compare a snapshot against a separately retained digest:

```sh
python Scripts/reference_recovery_audit.py \
  --event-id "$EVENT_ID" \
  --expected-sha256 "$PREVIOUS_SHA256"
```

A mismatch fails the check, but does **not** distinguish authorized
progress from unauthorized changes. A party who can rewrite both the
database and a self-hash can forge an internally consistent new bundle.

## Operator handoff evidence packet (reference only)

Maintain an out-of-band record of: event identifier and scoped source;
sender state, number of attempts, failure category, quarantine timestamp;
the non-payload sender digest; receiver evidence status and content digest;
each reviewer UUID, decision and time; any inconsistency or unresolved
unknown state; the current/previous snapshot checksums; and a proposed
hold, investigation or approved redelivery action. Never include test
database passwords, challenge tokens, raw event payloads or unbounded
exception strings in the packet.

The reference audit exporter includes legacy reviews from Mission 216
as `legacy_unverified`: **these cannot be promoted into verified
receipt evidence retroactively**. Its checksum is deterministic for the
observed state, but no signed chain, independently administered audit
storage or immutability guarantee has been implemented.

## Explicit exclusions and follow-up requirements

- No autonomous alerting, poison-message classifier, production
  scheduler, disaster-recovery automation or retention/purge policy.
- No third-party recipient, broker, transport layer security or
  independently administered multi-region deployment.
- No consensus on what qualifies as trusted `applied` or `missing`
  evidence. A matching digest only detects a mismatch against the local
  reference representation; it does not prove provenance.
- No normative GenX or official BrAPI version 2.1 change.
- No blanket exactly-once sending guarantee. Receiver deduplication
  depends on retained source/event keys and has a different failure model
  from outbox acknowledgment.

**Escalation trigger:** Until D-22 identity/authorization and receipt
attestation questions are resolved, *any* real-world conflicting or
unverifiable receipt must be held for a human authority decision, not
resubmitted using this reference harness.

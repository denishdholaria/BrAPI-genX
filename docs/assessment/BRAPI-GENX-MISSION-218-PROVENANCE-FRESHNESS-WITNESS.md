# Mission 218 — Disposable receipt provenance, freshness and offline audit witness

**Status:** Experimental reference assurance, not normative specification.  
**Baseline:** Mission 217 merged main at `aff35ca805f1b39edc29c0a720ee4162d0cecdf4`.  
**Decision boundary:** D-22 **remains deferred**. D-24 and D-25 decisions are unchanged.
No BrAPI v2.1 or GenX wire contracts, operation registry, conformance assertions, production authentication profile or scientific payload semantics change.

## Problem

The Mission 217 digest matched a sender payload against an unauthenticated receiver response. The source identifier came from the reviewer, not a pre-existing sender-side event binding. Receiver evidence lacked a freshness window and one-time replay check. A self-hashed audit export could be replaced together with its checksum.

## Bounded reference implementation

1. **Enrollment before quarantine:** `ReferenceProvenanceReview.bind_source` stores the exact synthetic source and receiver labels against an existing sender event, only while it is `pending`, `leased` or `retry_wait`. The first binding wins; later attempts to substitute either label fail. No new binding can be enrolled during dead-letter review. This is a *sender test harness namespace*, not a trusted tenant, principal or delegated source-identity authority.
2. **Standalone receiver process:** `Scripts/reference_receiver_attest.py` reads only the independently isolated receiver PostgreSQL service. A disposable, locally configured shared key produces an HMAC-SHA-256 (Hash-based Message Authentication Code using Secure Hash Algorithm 256-bit) over a narrowly typed evidence envelope containing source, receiver, event, payload digest, receipt identifier, unique request challenge and issuance epoch. This program does not import sender code. No HTTP endpoint or public protocol is introduced.
3. **Authorization before observation:** `operator_review_attested` requires exact Boolean `True` from an *untrusted, simulated* operator approval callback before accessing the sender database or invoking the receiver. Missing source enrollment fails closed.
4. **Strict receipt checking:** Exact fields, lower-case digest, source/receiver/event scope, signed challenge, bounded clock skew, maximum age, and evidence state are verified before any requeue. A valid test MAC means *only that the configured shared key was used*; it does not prove which system used it.
5. **Persistent sender replay evidence:** The receipt identifier is unique across provenance review rows. Reusing the previous challenge or a previously consumed receipt identifier is held in quarantine. Successful and unsuccessful reviews are transactionally auditable in `genx_reference_recovery_reviews`, `genx_reference_receipt_evidence` and `genx_reference_provenance_reviews`. No raw payload, original receipt, HMAC, or shared key is stored.
6. **No implicit delivery:** A correctly signed, fresh `applied` or `missing` claim permits only an audited **requeue**. Sender acknowledgment still requires a separately obtained, current-lease delivery outcome from the receiver.
7. **Detached audit witness:** `Scripts/reference_audit_witness.py` can seal an existing read-only event export using an **independent** witness key and can verify it from files offline, without reading either database. If the original witness is retained separately, rewriting the audit and recalculating its public SHA-256 checksum will be detected by the offline check. The witness key must not be reused as the receiver receipt key. Neither a self-checksum nor a test HMAC constitutes a trusted third-party timestamp, immutable storage, public-verifiable digital signature or external audit authority.

## Replay window and failure disposition

The synthetic default replay window permits a receipt at most **120 seconds old**, with up to **10 seconds** future clock skew. No trusted time synchronization exists. Older, future-dated, malformed, unsigned, bad-MAC, wrong-source, wrong-receiver, wrong-event, wrong-challenge, and reused-receipt claims remain in `dead_letter`. Inconsistent receiver effects or a conflicting payload digest remain held even when the envelope MAC is correct. The receiver may sign a false claim if its test key or runtime is compromised; the experiment cannot defeat that.

## Verification scope

- `Scripts/test_reference_provenance.py`: offline strict envelope, type, signature, source/receiver/event binding, challenge mismatch, age/future limits and weak-key negative tests.
- `tests/test_reference_provenance_postgres.py`: two independent disposable PostgreSQL services, signed receipt emitted by a separate receiver interpreter, held conflicts, illegal late enrollment, approval preflight, persisted receipt-identifier replay refusal, requeue versus delivery-acknowledgment, and detached witness verification in a separate interpreter after a modified export's public digest was recomputed.
- Both dedicated PostgreSQL and static-conformance workflows watch Mission 218 implementation and regression inputs. The PostgreSQL workflow runs the new database suite; static conformance runs the pure receipt tests; the workflow-scope mutation guards require both.

## What remains undecided

D-22 continues to govern actual principal/tenant binding, independent credential issuance and rotation, service identity, receiver trust roots, legal evidence retention, audit key custody, system clock authority, operational replay policy, authorization and revocation. The reference table's enrollment function is not protected by production roles; the operator callback is synthetic; in-band possession of a shared key is neither key governance nor independently established receiver identity.

**Merge gate:** Run and review the existing full hosted check matrix on the exact final branch head. Do not merge on code inspection or isolated offline tests alone. Post-merge run status must be verified independently.

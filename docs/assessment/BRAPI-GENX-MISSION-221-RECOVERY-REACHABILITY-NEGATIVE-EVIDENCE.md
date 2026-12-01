# Mission 221 — Recovery reachability and authorization-bypass negative evidence

**Status:** Non-normative negative assurance for disposable reference code; **Decision 22 remains deferred**.  
**Baseline:** Mission 220 merged into `main` at `6cb381bdff6a2c55d6c96e89c64eeda503aa5103` with five successful post-merge checks and zero open pull requests.  
**Decision authority:** The maintainer alone can approve Decision 22. This mission neither approves a policy nor changes any published Breeding Application Programming Interface (BrAPI) version 2.1 or GenX contract.

## Question and finding

Can the stricter `ReferenceTrustBoundaryReview` introduced in Mission 219 guarantee that weaker recovery methods are inaccessible? **No.** The class is an optional Python test adapter, not an authorization boundary. Its method override rejects direct `reviewer.operator_review_attested(...)`, but:
- `reviewer.operator_review_verified(...)` is still inherited from `ReferenceReceiptEvidence`;
- explicit base-class invocation `ReferenceProvenanceReview.operator_review_attested(reviewer,...)` bypasses the override;
- `ReferenceProvenanceReview.bind_source(reviewer,...)` bypasses the guarded enrollment callback;
- an independently retained `ReferenceRecovery` coordinator still exposes `operator_review(...)` with synthetic approval and a raw receiver-state claim; and
- the disposable sender test database uses a writable application connection with no independently enforced database-role barrier preventing a direct outbox state update.

These are **reachable reference/test paths**. They are not proof that a publicly deployed service exposes equivalent calls, and the repository does not contain an approved protected service whose boundary has been independently evaluated.

## Source-derived reachability matrix

`Scripts/check_d22_recovery_reachability.py` resolves a pinned single-inheritance graph from the Python Abstract Syntax Tree (AST) and records seven source-defined paths:

| Path | Actual resolution | Result/limit |
|---|---|---|
| Guarded direct `operator_review_attested` | `ReferenceTrustBoundaryReview` | Explicit subclass rejection |
| Guarded `operator_review_verified` | Inherited from `ReferenceReceiptEvidence` | Content-only path remains callable |
| Base-qualified `operator_review_attested` | `ReferenceProvenanceReview` | Bypasses subclass rejection when invoked on guarded instance |
| Base-qualified `bind_source` | `ReferenceProvenanceReview` | Bypasses subclass enrollment callback |
| Base-qualified `operator_review_verified` | `ReferenceReceiptEvidence` | Old content-only path remains callable |
| Guarded `operator_review_guarded` | `ReferenceTrustBoundaryReview` | Still uses synthetic approval, key registry and clock |
| Separate `operator_review` | `ReferenceRecovery` | Raw operator review reachable independently |

The AST inventory also checks recognizable pending-state update string constants for three older review methods, preserves the Mission 220 full-method inventory, and refuses unexpected changes in the known inheritance and method-resolution graph. `--json` emits the evidence for inspection; no assertion of runtime authorization or full call-graph completeness is made.

## Reproducible negative controls

`tests/test_reference_reachability_postgres.py` runs against the existing **two disposable, independently isolated PostgreSQL services**:

1. **Denied guarded enrollment can be bypassed.** The guarded callback rejects enrollment, yet direct base-class `bind_source` stores the same source/receiver binding while the event is eligible.
2. **Inherited content-only review can requeue.** A synthetic `missing` claim from a caller-provided callback makes the `dead_letter` event `pending` without consulting the independent receiver, and the audit snapshot labels the result `legacy_unverified`.
3. **Base-qualified signed review can requeue.** The guarded subclass rejects `operator_review_attested`; explicit `ReferenceProvenanceReview.operator_review_attested(reviewer,...)` accepts a fresh claim created by a caller holding a disposable test key. Its audit field may say `verified` solely because the keyed message matches, **not because receiver identity was authenticated**. The result remains `pending`, not `delivered`.
4. **Independent coordinator can requeue.** Raw `ReferenceRecovery.operator_review` accepts a synthetic `missing` observation with caller-supplied approval, without an independently observed receiver event. The evidence remains `legacy_unverified`.
5. **Database role can bypass application review.** A directly executed, privileged `UPDATE` reopens a quarantined disposable event without inserting any recovery review. This demonstrates an unprotected test role, **not** a production credential or general cross-tenant SQL exploit.

Every negative control verifies the outbox state and **absence of independent receiver delivery effects**. These tests intentionally demonstrate bypass *possibility*; they do not promote a forged claim to an authenticated receiver record, nor deliver a message automatically.

`Scripts/test_d22_recovery_reachability.py` regression-tests the source graph, method-origin resolution, subclass rejection, new/unlisted review methods, weakened SQL requeue witnesses, and the Decision 22 deferred-state marker. The source guard and its tests run in both static-conformance pipelines; the negative PostgreSQL suite runs in the existing separate sender/receiver database workflow. Source watches and mutation guards make those test obligations visible and fail closed if disabled.

## Approval and migration gate — what would be required

The preferred **candidate** is an isolated protected runtime rather than reliance on Python subclass conventions:

1. **Identity and enrollment authority (D-22-A):** Bind actor, tenant, sender and intended receiver through a trusted identity and membership decision before observing or editing event state. Do not accept caller-provided `authorize=True` as a credential.
2. **Trusted receipt key custody (D-22-B) and clock (D-22-C):** Verify receiver identity and time against independently administered trust roots, with revocation, replay, outage, and compromise evidence. Cryptographic message authentication codes alone prove shared-key possession.
3. **Protected database permissions (D-22-E):** Ordinary runtime roles must lack direct `UPDATE` rights for quarantined events except through a reviewed, authorization-enforcing database boundary. Verify fresh principal permissions before reading, reviewing or requeueing; do not rely on subclass-only checks.
4. **Historical evidence (D-22-D):** Keep `legacy_unverified` history distinct from keyed and independently witnessed evidence, with explicit offline witness custody and retired-key archival policy.
5. **Reversible cutover:** Inventory all actual routes, direct method calls and database principals in a deployed protected service; prove no bypass via inherited/base-class calls or raw database writes. Exercise unauthorized tenant, revoked operator, forged key, clock rollback, and direct role escalation. Rollback must not reopen weak access.

No protected production runtime, independent authorizer or accepted security policy was introduced. Before ratification, these are proposed gates only.

## Explicitly *not* established by this mission

- No claim of a complete Python call graph or proof of external service-route reachability; the analyzer is **limited to four pinned reference classes**.
- No claim that any production tenant database role can execute the demonstrated test-environment direct write.
- No production authentication, tenant isolation, receiver attestation, trusted clock or authorization certification.
- No automatic delivery acknowledgment from any manual receipt review: requeue is not delivery.
- No approval of Decision 22; accepted Decisions 24 and 25 remain unchanged.

**Acceptance:** Merge only after the complete applicable hosted pre-merge matrix passes on the final head. Verify the post-merge checks on the actual `main` merge commit separately, record closure evidence and zero open pull requests.

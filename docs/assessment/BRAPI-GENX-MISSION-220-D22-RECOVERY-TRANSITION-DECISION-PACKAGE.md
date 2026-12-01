# Mission 220 — Decision 22 recovery identity and legacy-path transition package

**Status:** Draft for maintainer review; **no security decision accepted**.  
**Baseline:** Mission 219 merged, six post-merge checks successful, `dc527e34594f9cd01fceb5d9fa1e1301d4a85d7d`.  
**Authority:** [Project Decision Authority](../governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md) — the project maintainer decides; an implementation agent cannot ratify Decision 22.  
**Scope:** Experimental recovery reference code only. No published Breeding Application Programming Interface (BrAPI) version 2.1 or GenX contract change; no production authentication, tenant policy, key issuer, trusted time, data migration or enforcement switch.

## Executive determination

Mission 219 introduced signed, key-epoch-aware receipts and clock comparison to a **separate optional experimental path**. That does not yet provide trustworthy identity, authorization or independent attestations. Earlier manual recovery methods remain callable. Therefore **do not require or advertise a production-grade guarded review**, and **do not retire or reinterpret historical reference evidence**, until the maintainer resolves the security trust and compatibility decisions.

The existing [Mission 208 decision packet](BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md) retains its 22 draft scenarios (18 Decision 22 candidates and four Decision 24 constraints). This assessment is a narrower *recovery operations supplement*, not a replacement for the 22-case security matrix or an approval.

## Decision-ready options (not adopted)

| Item | Preferred candidate for maintainer consideration | Alternative and trade-off | Required approval boundary |
|---|---|---|---|
| **D-22-A — Enrollment** | Bind event, tenant, actor, sender, and receiver through an independently authorized registry before queueing | Self-asserted source identifiers are simpler but forgeable; single-service ownership reduces flexibility | Authenticated principal and tenant source of truth, resource ownership checks, revocation behavior |
| **D-22-B — Receipt keys** | External issuer or trusted workload identity with scoped receiver keys and revocation distribution | Local symmetric shared keys are portable but do not authenticate an independent receiver; machine identity infrastructure adds operational complexity | Issuer and key custodian, purpose separation, rotation windows, compromise response |
| **D-22-C — Clock** | Authenticated time and durable one-time challenge/receipt binding | Sender clock and two synthetic samples are inexpensive but susceptible to correlated compromise | Trusted time provider, skew bounds, failure and replay treatment |
| **D-22-D — Audit integrity** | Independently retained externally witnessed checkpoints, separately administered verification roots and historical validation rules | Self-checksums and symmetric keyed witnesses are inadequate when their keyholder is compromised | Witness custody, retention period, historical key retirement, legal/privacy review |
| **D-22-E — Recovery retirement** | Inventory, owner approval, isolated protected shadow verification, controlled cutover, explicit retirement | Continue legacy test-only paths or globally enable a guarded path; the latter implies unsupported policy guarantees | Compatibility, failure injection, operational rollback, independent dual-tenant proof |

The preferred options are **recommendations to the maintainer**, not decisions. The candidate alternatives and negative evidence requirements are captured in the machine-checkable fixture: `docs/assessment/fixtures/mission220_d22_recovery_transition_candidate.json`.

## Exact source-reachability inventory

The fixture identifies seven presently defined recovery-related methods, including guarded and legacy paths:

| Method | Evidence tier | Proposed disposition |
|---|---|---|
| `ReferenceRecovery.operator_review` | Raw receiver-state assertion, synthetic approval | Reference-only; do not claim verified receiver identity |
| `ReferenceReceiptEvidence.operator_review_verified` | Source/content digest, synthetic approval | Reference-only; unauthenticated digest cannot authenticate receiver |
| `ReferenceProvenanceReview.bind_source` | Caller-supplied pre-quarantine enrollment | Reference-only; no independently checked principal or tenant ownership |
| `ReferenceProvenanceReview.operator_review_attested` | Test shared-key receipt, freshness and replay checks | Reference-only; shared key issuer and receiver identity unresolved |
| `ReferenceTrustBoundaryReview.bind_source` | Guarded synthetic enrollment callback | Optional experiment only; caller can forge approval |
| `ReferenceTrustBoundaryReview.operator_review_attested` | Subclass-level denial of direct old method | Preserved denial; does **not** prohibit base-class calls or inherited methods |
| `ReferenceTrustBoundaryReview.operator_review_guarded` | Versioned test key and sample-clock review | Optional experiment; not a protected service security policy |

**Caution:** This is an Abstract Syntax Tree (AST) *method-definition inventory*, not a dynamic call graph, proof of all consumers, visibility enforcement, or an indication that those paths have been retired. Python callers can invoke unbound base-class methods on subclasses where types permit. There is no authenticated production runtime in which these experimental classes are guaranteed to be the only entry points. The database has legacy audit records explicitly classified as `legacy_unverified`; they must never be silently promoted to trusted attestations.

## Migration sequence and gates

**Stage 0 — Inventory (evidence-only, current):** Pin existing entrypoint definitions, review Mission 208/219 trust assumptions, and mutation-test that the inventory cannot silently shrink. This stage may proceed without changing policy.

**Stage 1 — Authority decision (blocked):** The maintainer explicitly resolves D-22-A through E, including non-disclosure and denominator of authorization decisions. No acceptance is inferred from a passing candidate validator.

**Stage 2 — Isolated protected shadow experiment (blocked):** Using a genuinely independent authorization authority and independently administered recipient, test forged enrollment, revoked operator, wrong tenant, key compromise, time compromise, replay, and evidence chain restoration. Verify *after-state* and assert receipt evidence cannot itself acknowledge delivery. Do not use synthetic callbacks as independent proof.

**Stage 3 — Cutover (blocked):** Only after maintainer-approved compatibility and rollback policy, make weak recovery paths unreachable at the protected runtime boundary. Include tests that an operator cannot bypass enforcement using a base-class method, direct database access or a separate route. A toggle alone, default arguments or subclass denial is insufficient.

**Stage 4 — Retirement and archival (blocked):** Preserve accurate historical classifications. Require approved retained witnesses and key-rotation rules, migration/equivalence evidence, and a rollback that does not reopen a known authorization bypass. Historical audit formats must not be silently reauthenticated or erased.

No stage may advance on the strength of static guard checks alone. The fixture sets stages 1–4 to `blocked-pending-maintainer`.

## Negative guarantees and concrete threat acceptance

1. **Receiver compromise:** A holder of an active receipt secret may forge a valid `missing` or `applied` claim. The current guarded experiment may requeue on such a claim. It still must **not mark the event delivered** without fresh acknowledged delivery.
2. **Witness compromise:** A holder of an active symmetric witness secret can reseal a tampered export. Historical checkpoint trust requires separate custody and historical verification policy.
3. **Authorization bypass:** Synthetic `authorize` and `authorize_enrollment` callbacks may return fabricated approval. Derived classes do not prevent a caller from using base-class recovery methods.
4. **Clock compromise:** Agreement between two untrusted clocks does not prove freshness. Correlated manipulation can satisfy a bounded-difference check.
5. **Tenant conflict:** A source string does not establish source-to-tenant/principal ownership, even when its digest is signed. Independently verify the tenant and actor identity before data access.
6. **Legacy evidence:** Rows marked `legacy_unverified` are historical observations only, not retroactively validated receipts.

## Executable evidence and safeguards

`Scripts/check_d22_recovery_transition.py` checks the fixture's exact draft-only status, five unanswered decisions, seven source-defined entrypoints, and five lifecycle stages. It inspects the Python Abstract Syntax Tree to detect missing, renamed, or newly introduced `review` and `bind_source` methods in the four inventoried reference classes; it also checks that the subclass's direct legacy method still raises, and verifies source markers indicating Decision 22 has not been ratified.

`Scripts/test_d22_recovery_transition.py` mutation-tests approval inflation, fake deployed proof, dropped options, missing/renamed or invented methods, changed dispositions, duplicate JavaScript Object Notation (JSON) properties, unapproved cutover, and decision-source drift.

Both scripts are mandatory static-conformance workflow steps and included in the existing failure-diagnostic collection. They **do not execute or certify runtime authentication, authorization, receiver identity or tenant isolation**.

## What the maintainer must explicitly decide next

The project authority should record a decision for each D-22-A through E with selected alternative, rationale, deployment impact, reversibility, evidence to collect, and approval reference. Absent that record, all implementation can do is retain clear uncertainty, prepare isolated test plans and maintain accurate negative guarantees.

**Mission 220 success means an evidence-backed decision package and drift tests are merged. It does not mean Decision 22 is accepted or the recovery system is ready for production.**

# Mission 219 — Key custody, source enrollment and clock-authority threat model

**Status:** Experimental reference assurance only; no ratified authentication, authorization, trusted time, retention or service identity.  
**Baseline:** Mission 218 merged and post-merge verified at `d889cfecd9fec9c60bb7724f60af130001e51d68`.  
**Decision:** **D-22 remains deferred**. D-24/D-25 approved policy is unchanged. No released GenX/BrAPI 2.1 schemas, operations or conformance contract changes.

## Why Mission 218 did not settle receipt trust

A keyed receipt is only evidence that *some* holder of a shared secret produced the message. It does **not** establish which receiver, principal or tenant held the key. The sender still lacked a ratified key issuer, enrollment authorizer, external time authority, key revocation protocol, and independent witness custody. An honest-looking signed `missing` receipt can be forged by a compromised active keyholder, with or without any actual receiver query.

The existing Mission 216–218 reference reviews are still callable and therefore **not globally hardened**. Mission 219 intentionally adds a separate, opt-in laboratory path instead of quietly converting experiments into production security policy.

## Experimental countermeasures

1. **Purpose-separated key epochs.** `KeyEpoch` / `KeyRing` carry immutable caller-injected key identifiers, usage purpose (`receipt` versus `audit`), start/end times and optional revocation time. Verification selects *only* the locally configured key identified by the signed `key_id`; no fallback to other keys, missing-key acceptance or implicit network key discovery. The signer in the independent receiver interpreter supports optional `--key-id` without importing sender code, retaining the Mission 218 command unchanged for existing tests.
2. **Explicit enrollment preflight.** The opt-in `ReferenceTrustBoundaryReview.bind_source` requires a typed operator identity and an exact-Boolean synthetic approval callback before querying the sender database. Failed, absent, throwing or truthy-but-not-`True` callbacks refuse enrollment. After approval, Mission 218's first-binding-wins, pre-quarantine transactional rule still applies. **The callback is not a trusted authority**, and earlier direct enrollment paths remain available.
3. **Strict sample-clock fence.** The guarded opt-in review requires a *separately supplied* test clock callback, sampled immediately before and after receiver observation. Both readings must agree with the local wall clock within 10 seconds, and the second reference-clock sample must not move backward. Failure prevents requeue. This defends only simulated drift/rollback; correlated compromise, clock manipulation within tolerance, dishonest clock providers and network-time failure are not eliminated.
4. **Versioned receiver evidence.** Only the independent receiver's exact, purpose-specific keyed envelope can be projected through a per-review *ephemeral*, internal HMAC (Hash-based Message Authentication Code) adapter to the existing Mission 218 transaction. The adapter preserves verified receipt identifier, timestamp, sender/receiver/event binding, challenge and payload state. **It does not generate a receiver receipt on its own** or grant an acknowledgment. Unsupported/unknown/retired/revoked keys, wrong scope, forged `key_id`, incorrect message authentication code and clock disagreements cannot cause requeue in this opt-in path.
5. **Detached witness key rotation.** Versioned audit witnesses bind event, export checksum, explicit witness-key identifier and sealing time. The verifier selects an independently configured audit-purpose key epoch and checks offline contents, epoch and clock conditions. `enforce_key_separation` rejects a shared byte-for-byte receipt/witness secret when both key rings are supplied. This does not establish public verifiability, external key custody, real timestamps or append-only history. Under this conservative experiment, revocation also refuses historical witnesses signed by that key; trusted archival validation remains unresolved.
6. **Old paths preserved.** No migration or published schema changes. Older Mission 218 audit entries remain intelligible; the guarded path feeds the existing transactional recovery audit with a verified projection, but **does not persist the original versioned receipt, key identifier, or independent clock samples**. This is a deliberate limitation and must not be represented as independently attestable historical key-epoch evidence.

## Threats, observed controls and residual risk

| Threat | Guarded experiment | Residual limitation |
|---|---|---|
| Wrong or forged source enrollment | Exact approval callback before database access; immutable event binding | Synthetic callback can itself lie; legacy direct enroll remains reachable |
| Substituted or guessed receiver key | Signed key identifier and locally configured purpose-specific key ring | Registry is caller-maintained; no external issuer or independent service identity |
| Expired key or revoked key | Reject beyond validity interval or after supplied revocation time | No revocation propagation, secure key distribution, emergency key-erasure guarantee |
| Changed receipt state, event or payload | Versioned HMAC with previous digest/scope comparison | Compromised active key can sign false evidence |
| Captured receipt replay | Fresh random challenge and sender-durable receipt-identifier check from Mission 218 | Denial-of-service, compromised clocks and missing key custody are not solved |
| Clock skew, rollback or unavailable clock | Two clock samples and comparison to local time; refusal on disagreement | Both clocks may be manipulated; no ratified trusted time source |
| Rewritten audit and public checksum | Detached versioned witness; independent audit-purpose key | Witness+key compromise, checkpoint loss and key revocation prevent independent assurance |
| Direct delivery acknowledgment from receipt | Guarded review calls the existing audited requeue path only | Existing raw review methods remain explicitly opt-in and untrusted |
| Old witness after key retirement | Fails closed without active key in this experiment | Historic evidentiary validity needs separate governance |

## Deliberately demonstrated failure

A forged `missing` receipt signed with an **unrevoked compromised active key** passes the local cryptographic check and can permit a **requeue**, despite the receiver never having observed the claim. This is **not** an assertion of secure receiver identity. The sender still does not transition to `delivered` merely because of that receipt. If key compromise is recognized and represented by a revoked key epoch, later verifications fail closed, but already-authorized actions are not undone.

## Test and acceptance boundary

- Offline negative controls: `Scripts/test_reference_trust_boundary.py` exercises epoch selection, two-key rotation, no-fallback verification, revoked and unknown keys, key-id tampering, purpose separation, weak key rejection, clock drift and the deliberately undetectable forged receipt.
- Dual-disposable-PostgreSQL integration: `tests/test_reference_trust_boundary_postgres.py` exercises pre-query enrollment denials, the standalone independent receiver signer, fresh requeue without implicit acknowledgment, revoked/expired/unknown key failures, clock skew/rollback, wrong scope/content, denied operator review, intentional compromised-key limitations, detached witness tampering with recomputed public checksum, and the deliberately successful forged replacement witness when an active audit key is compromised.
- Both static and PostgreSQL workflows watch all new implementation/test files. Source-watch regression guards require new suite commands.

**Merge gate:** full pre-merge hosted matrix on exact final head, then six post-merge checks on the actual main merge commit and zero open pull requests. Do not describe Mission 219 as a production security upgrade.

## Decision backlog to put to the architecture authority (not ratified here)

- **D-22-A:** Source and receiver enrollment ownership and tenant/principal-to-source binding authority.
- **D-22-B:** Independent receipt key issuer, key provisioning, rotation overlap, revocation distribution and credential compromise incident-response policy.
- **D-22-C:** Trusted time authority, acceptable skew, clock failure and signed timestamp requirements.
- **D-22-D:** Audit witness retention, independent custodian, revocation versus historical validity, verifiable log anchoring and restoration.
- **D-22-E:** Which manual recovery operations, if any, may become mandatory service-wide and under whose authorization.

These are review questions only, not adopted governance decisions. A follow-on mission could implement deterministic persisted key-epoch observations and detached clock evidence **only after** the appropriate trust assumptions are approved.

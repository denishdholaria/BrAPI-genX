# Mission 212 — Replay access-boundary preflight evidence

**Status:** BOUNDED REFERENCE-ONLY ASSURANCE. This is not a deployed authentication
or authorization implementation and does not complete Mission 210's broader
replay-security or external-effect coordination scope.
**Baseline:** `499c7dcaac37f5fdfaa7c6347dd967788a91a903`
(Mission 211 merged, all post-merge checks passed).
**Decision authority:** D-24 and D-25 accepted on 2026-11-03;
**D-22 remains explicitly deferred**.

## Confirmed architectural gap

The existing `PostgresIdempotencyStore.claim()` and `.get()` methods are raw
storage operations with scoped composite identifiers and fingerprint matching.
They can return stored responses and replay/conflict dispositions, and do not
themselves authenticate credentials or check permissions. The storage tests
in Missions 209–210 correctly prove durability and expiry—not security
enforcement. The separate in-memory reference server explicitly has no
authentication. This boundary cannot be closed merely by adding an
authorization-looking parameter to the database store.

Sources of authority:
- `Specification/BrAPI-GenX/DECISIONS.md`: accepted D-24/D-25, deferred D-22.
- `docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md`: D-24 mandates
  fresh identity, operation and result authorization before replay disclosure.
- `docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md`:
  policy options and 22 candidate cases, not runtime proof.
- `docs/assessment/BRAPI-GENX-MISSION-209-REAL-POSTGRESQL-MULTIPROCESS-IDEMPOTENCY.md`.
- `docs/assessment/BRAPI-GENX-MISSION-210-IDEMPOTENCY-RESPONSE-RETENTION.md`.

## Narrow implementation

`src/brapi_genx/replay_boundary.py` supplies a small, reusable **reference
integration adapter** for Python, not a public BrAPI operation or normative
contract. It is deliberately independent of the Python PostgreSQL dependency
so its preflight can be tested offline.

For *every* `claim` or `get` attempt, including valid replay, conflicting
fingerprint, and retained tombstone, it:

1. Obtains a fresh `VerifiedActor` from a separately trusted authenticator
   callback; rejects malformed identity assertions.
2. Requires a fresh **exact boolean True** operation-authorization callback.
3. Requires a fresh **exact boolean True** result-disclosure authorization
   callback. The external service MUST supply actual resource/tenant permission
   checks; neither a key nor advertised capability scopes establish permission.
4. Constructs the composite tenant/client/principal namespace only from
   verified identity assertions. The caller cannot supply an arbitrary tenant.
5. Touches `PostgresIdempotencyStore.claim/get` **only after** those checks
   succeed. Denied/failed identity or policy checks use one generic
   `AccessDenied("request not authorized")` with no storage access or
   stored-record existence, fingerprint, or response metadata disclosure.

The adapter does not issue Hypertext Transfer Protocol (HTTP) status codes,
implement OpenID Connect (OIDC), select a Role-Based Access Control (RBAC)
model, define permission scopes, or modify raw store methods. The original
stores remain directly callable, and deployed enforcement depends on actual
service integration that prevents bypasses.

## Verification

- `python Scripts/test_replay_boundary.py`: nine offline mutation tests with
  synthetic authority decisions and a spy store. Covers valid selection,
  per-attempt recheck, missing/invalid credentials, revoked operation and
  disclosure permissions, truthy-but-not-boolean decisions, callback failure,
  invalid request fields, and independent namespace derivation.
- `python -m pytest tests/test_replay_boundary_postgres.py -q`: runs only when
  `GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED=1` and an explicit
  `GENX_IDEMPOTENCY_DSN` are set. Uses the disposable PostgreSQL 16 workflow,
  synthetic authority callbacks, a store-operation spy, real persisted private
  results, and independent verified tenant/principal contexts. After revocation,
  both same-fingerprint replay and conflicting-fingerprint requests are refused
  before storage. Cleanup targets individual generated identities only.
- The offline suite is mandatory in static conformance, with a workflow-scope
  guard. Both suites run in the real PostgreSQL workflow alongside its existing
  multiprocess, retention and cross-language tests.
- No new registered static or live GenX probe or published schema is introduced.

## Unresolved security and delivery risks

**This is not a security certification or an authorization implementation.**
Synthetic callbacks *model* trusted identity/authorization; no independently
implemented real service, token verifier, resource-authority integration,
permission revocation propagation, security audit or black-box attack test has
been demonstrated. The callback signature here does not itself establish
object-level permission semantics and does not verify any external identity
provider. A system using this reference adapter with a permissive callback
would be insecure.

Preflight checks and the store call are not one atomic, linearizable
authorization snapshot: permission changes can race between checks and data
access. The raw store can bypass this adapter; service architecture must make
the actual enforcement boundary mandatory. Access-denial semantics must be
ratified as part of D-22, not inferred from the generic Python exception.

**External effect coordination is not tested or implemented in this mission.**
The next bounded slice should model a transactional mutation/outbox path and
fault-injected recovery before claiming safe external effects. No
universal exactly-once execution, independent certification, or production
deployment readiness is claimed.

**Review gates:** all required static/live/differential checks, real database
workflow, and specification generation green on the exact final head,
followed by merged-main verification.

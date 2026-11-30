# Mission 208 — D-22 security-contract decision packet

**Status:** **NON-NORMATIVE DRAFT — MAINTAINER DECISION REQUIRED.**
**Baseline reviewed:** `418f7d088095195e61816e3c523d69dbeebf8101` (Missions 206 and 207 already merged).
**Authority:** project maintainer, under
[project decision governance](../governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md).
**Purpose:** prepare an implementable, falsifiable decision for D-22
(authentication, authorization, organization/tenant isolation, and
access-control semantics), without claiming to have implemented or ratified
security requirements.

## 1. Verified specification evidence

1. `Specification/BrAPI-GenX/DECISIONS.md` explicitly leaves **D-22 deferred**.
   ServerCapability `scopes` are described as required; ServerAuthProfile
   `scopes` as issued *or* required. Absence, blank entries, and the `none`
   profile lack ratified meanings.
2. `Core/ServerInfoV3/Schemas/ServerInfoV3.yaml` advertises capabilities and
   profiles. A profile is **a claim made by a server**, not proof of
   authentication or effective permission enforcement. The example fixture
   advertises `oidc`, but the Python test server accepts and ignores bearer
   tokens and contains **no authentication**.
3. `RFC-001-GenX-Skeleton.md` proposes OIDC
   (OpenID Connect), JWT (JSON Web Token) validation, verified issuer
   and audience, tenant membership and rejection of inappropriate signature
   algorithms. It explicitly remains a **proposal**, not a ratified D-22
   policy. The inherited version 2.1 bearer-token contract is separate.
4. The **accepted D-24/D-25 architectural direction** establishes composite
   tenant/client/principal/operation idempotency identity, independent
   request fingerprints, fresh authentication *and* authorization before
   replay disclosure, non-disclosure of another principal's stored result,
   and shared durable production state. This does **not** settle the broader
   D-22 identity provider, role/scope vocabulary or general denial policy.
5. The accepted architecture distinguishes **operation authorization** from
   **result authorization**. Possession of an idempotency key does not grant
   either permission. A development-reference response is not evidence
   that these checks operate in production.

## 2. Architecture recommendation — for maintainer review, not adoption

| Dimension | Candidate baseline | Alternative / unresolved decision |
|---|---|---|
| Credential verification | OIDC discovery or pinned trusted issuer; issuer, audience, expiry, signature algorithm and current key validation; fail closed | Opaque bearer introspection or mutual Transport Layer Security (mTLS) for machine clients; require issuer trust and rotation policy |
| Tenant selection | Explicit organization context constrained to verified membership; never treat an arbitrary client-supplied organization header as authority | Single fixed organization per principal; decide delegated and multiple-membership selection |
| Client and principal | Preserve authenticated client identity and effective actor; service accounts identified separately from delegated users | Token exchange, workload identity, on-behalf-of protocol and delegation revocation rules |
| Authorization decision | Explicit operation, tenant membership, and resource-level decision; deny by default and enforce at the runtime boundary | Role-based access control (RBAC), attribute-based access control (ABAC), or a policy decision service |
| Scope semantics | Distinguish **granted/issued** token scopes from **required** operation permissions; ServerInfo strings are hints only | Resolve inheritance, capability versus per-operation mapping and blank/missing values before editing schemas |
| Data isolation | Tenant predicate at every storage/read/query path, including pagination counts, worker jobs, exports, provenance and logs | Database row-level security (RLS) as defense in depth; physical versus logical tenant partitioning |
| Replay security | Revalidate current principal, operation permission and result permission on every replay, as already required by D-24 | Final denial status, same-tenant delegation rules and protection for result-expiry metadata |
| Denial/observability | No disclosure of key existence, cross-tenant record identity or protected result; internal auditable reason codes without external details | Exact use of 401, 403 or 404, logging retention and side-channel thresholds |
| Deployment | Testable protected reference only **after** security policy approved; keep current anonymous reference visibly insecure | Dedicated external implementation pilot, independent operator, nonproduction credentials, isolated tenant fixtures |

**Decision tradeoff:** OIDC plus verified organization membership offers
broad vendor interoperability, but does not itself implement the application
policy. RBAC is simpler for coarse operations; ABAC supports controlled
organization/resource relationships but increases policy complexity. A
defense-in-depth RLS deployment is beneficial, yet no database product is
mandated by the GenX wire specification.

## 3. Threat and disclosure model

The minimum test environment should have organization A, organization B,
principal A1 (A only), principal A2 (A only), principal B1 (B only),
principal AB (both organizations), a service client, and a delegated
client. Use unique resource keys plus deliberately colliding logical
identifiers, two sets of permissions and a revocable membership record.
Capture evidence for reads, writes, search, pagination counts, async
worker results, completion polling, idempotency replay, and data export.

**Explicit adversarial paths:** missing/expired token; issuer/audience/
signature confusion; forged `tenant` and `actor` headers; wrong-
organization token; scope inflation; role or membership revoked after
issuance; client and principal mismatch; result permission revoked after
submission; key probing and unauthorized replay; accepted job producing
data in another organization; cross-tenant counts and timing differences.
Preserve exact request context and response status while removing secrets
from test logs.

The paired `fixtures/mission208_d22_security_candidate.yaml` records
**22 proposed test scenarios** across authentication, identity, tenancy,
authorization, delegation, advertisement and replay.
The expected results are **proposed behavioral outcomes, not observed
Hypertext Transfer Protocol (HTTP) statuses or passing conformance tests**.
The 4 D-24 scenarios express existing architectural non-disclosure
dependencies; the other 18 remain D-22 policy candidates.

## 4. Falsifiable approval and implementation gate

Before any normative schema or runtime security change, record decisions
on the following independently reviewable items:

1. Trusted issuers and verification mechanisms, supported identities
   (human, machine, delegated), credential renewal/revocation and keys.
2. Source of organizational membership and multi-organization selection.
3. Stable scope vocabulary, operation-to-permission mapping, object-level
   ownership and policy evaluation order.
4. Required versus issued scopes, omission and empty-scope meaning,
   `oidc` and `none` advertisement semantics.
5. External denial behavior, existence-hiding, audit redaction,
   observability and identity-level rate limiting.
6. Runtime enforcement and deployment configuration, including independent
   security test service, two tenant identities, durable storage and
   authorization-change refresh.

A separate **maintainer-authorized** implementation can then add a
protected service/reference profile. An independent service and persistent
tenant datastore must pass both positive and negative cases in isolation.
Each test needs initial authenticated identity, permissions, target
ownership, operation and actual result, independent after-state readback,
and a negative cross-organization query. No synthetic mock can be
promoted to independent service evidence. After authorization, versions
and compatibility need an explicit migration policy; do not overwrite
the existing anonymous reference or change official BrAPI 2.1.

## 5. Executable evidence guard

`Scripts/check_security_boundary_candidate.py` validates exact
draft-only status, original decision/source references, 22 complete
case identities, separation of accepted D-24 from undecided D-22,
and the actual prototype's lack of authentication. Its YAML (YAML Ain't
Markup Language) loader rejects duplicate properties.
`Scripts/test_security_boundary_candidate.py` mutation-tests forged
approval, false runtime proof, altered scenarios, omitted evidence,
ambiguous YAML and source-assumption drift. Both are mandatory hosted
static workflow checks.

**This gate proves only honest classification and source traceability.
It does not authenticate a request, enforce access or certify a service.**

## 6. Disposition

**Mission 208 can complete as a bounded security decision packet and
source-linked regression guard. D-22 itself remains OPEN.** No code,
wire schema, security enforcement or approval record is changed.
Mission 209 may separately prepare or execute durable idempotency
multi-process tests under existing D-24/D-25 architecture, but cannot
claim independent execution until a suitable persistent service exists.

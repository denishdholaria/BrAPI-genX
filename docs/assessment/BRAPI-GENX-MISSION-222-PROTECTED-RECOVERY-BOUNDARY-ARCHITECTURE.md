# Mission 222 — Protected recovery boundary: architecture and database privilege design

**Status:** Non-normative architecture candidate; **Decision 22 remains deferred and unapproved**.  
**Baseline:** Mission 221 merged into `main` at `7e39cb4cdb77bc3b9183f7f199562291501f3dd0`; all six post-merge checks passed; zero open pull requests.  
**Authority:** The project maintainer alone decides D-22-A through D-22-E. This mission does not approve security policy or authorize a runtime migration.  
**Scope:** Evidence review, trust-boundary design, least-privilege role proposal, and a falsifiable future test plan. No runtime code, database migration, role, policy, endpoint, or published BrAPI/GenX contract is changed.

## 1. Executive finding

The current recovery experiment has **no database-enforced least-privilege boundary**. The earlier Mission 221 direct-write test is valid as a negative control, but it must be interpreted precisely:

> The sender connection used by the hosted test suite is a PostgreSQL superuser. Mission 221 therefore proves that a superuser can directly reset a quarantined event without creating a review row. It does **not** prove that an ordinary application role can do the same, nor that an ordinary application role is currently denied.

The GitHub workflow configures the official PostgreSQL container with `POSTGRES_USER: genx_test`, and the same `genx_test` identity appears in `GENX_IDEMPOTENCY_DSN`. The official PostgreSQL image documentation states that `POSTGRES_USER` creates the specified user with superuser power. This is appropriate for disposable test setup, but it is not a least-privilege runtime test. See [Docker's PostgreSQL image environment-variable reference](https://github.com/docker-library/docs/blob/master/postgres/content.md#environment-variables).

## 2. Repository evidence — current state, not assumptions

| Finding | Evidence | Consequence |
|---|---|---|
| The sender test principal is a superuser | `.github/workflows/genx-persistent-idempotency.yml`: `POSTGRES_USER: genx_test`; sender DSN authenticates as `genx_test` | Mission 221's direct `UPDATE` is a superuser negative control only |
| Recovery classes reuse the same sender connection identity | `ReferenceOutboxCoordinator` retains `store.dsn`; `ReferenceRecovery` takes `coordinator.store.dsn`; receipt/provenance review takes the same recovery DSN | No distinct API, worker, recovery executor, or authority database principal is demonstrated |
| Reference migrations do not provision database roles or grants | `migrations/0001` through `0006` create tables/indexes/constraints; they contain no role creation, grants, revocations, default-privilege policy, row-security enablement, or row-security policies | Table access is inherited from the bootstrap role and database defaults; least privilege is not specified here |
| The outbox does not carry its own tenant column | `genx_reference_outbox.effect_id` references `genx_reference_business_effects.effect_id`; tenant/client/principal identity resides on the business-effect row | A protected transition must derive and compare tenant identity through the effect join, not trust a caller-supplied tenant |
| Source binding is event-scoped, not tenant-authoritative | `genx_reference_event_sources` binds event, source and receiver; it is not an independent principal/tenant registry | Source/receiver labels are not proof of tenant ownership or workload identity |
| Recovery review rows are not database-enforced append-only | `genx_reference_recovery_reviews` has no runtime privilege policy or mutation-blocking trigger in the reference migrations | The current audit is application-written evidence, not tamper-proof history |
| Row-Level Security (RLS) is not enabled by these migrations | No `ENABLE ROW LEVEL SECURITY` or `CREATE POLICY` statements in `0001`–`0006` | Tenant isolation cannot be inferred from these reference tables |

The source guard `Scripts/check_d22_protected_boundary.py` validates these statements against the current source and workflow. It deliberately does not claim that it has tested a restricted database role.

### Correction to Mission 221's evidence boundary

Mission 221 correctly called the SQL actor a *privileged test role* and explicitly disclaimed production conclusions. Mission 222 makes the privilege level exact: it is the bootstrap superuser created by the PostgreSQL container configuration. The negative control is retained as a superuser control, not re-labelled as an ordinary-role exploit.

## 3. Candidate security boundary

The preferred candidate is **separation of database authority, application execution, recovery execution, and evidence issuance**. It is not a single subclass, callback, shared connection string, or application feature flag.

### 3.1 Proposed trust flow

1. **Operator identity and tenant authority:** An independently provisioned identity authority authenticates the human or delegated actor, resolves current tenant membership, and checks current event-level recovery permission. A client-supplied actor or tenant field is never authoritative.
2. **Receiver evidence authority:** A separately provisioned receiver verifier checks the receiver identity, event/source/receiver binding, fresh challenge, receipt authenticity, replay state and time policy. It emits a durable evidence reference and digest. A sender callback or a sender-held shared secret is not independent receiver evidence.
3. **One-time authorization grant:** The identity authority issues a short-lived, event-bound, tenant-bound and actor-bound grant only after its authorization decision. The grant is single-use, revocable and tied to the independently verified receiver-evidence record. Exact credential format, lifetime, issuer, key custody and clock semantics remain D-22 decisions.
4. **Recovery executor:** A separate recovery service authenticates to PostgreSQL using its own credential. It can execute one narrow recovery routine; it cannot directly update the outbox, mint grants, or insert receiver evidence.
5. **Atomic database transition:** The routine locks and validates the grant, evidence, event, business effect and source binding; verifies that the event is still quarantined; consumes the one-time grant/evidence; changes `dead_letter` to `pending`; and writes the recovery audit in one transaction. Requeue is **not** delivery acknowledgement.
6. **Independent audit readback:** A read-only audit identity retrieves the recorded decision. Stronger tamper evidence requires a separately administered checkpoint/witness destination; a database superuser can still rewrite local database state.

The database can enforce that a grant/evidence record was written by a distinct database principal. It cannot, by itself, prove that the external identity or receiver-verification service made a truthful decision. Those issuers and their workload credentials are explicit roots of trust.

### 3.2 Candidate PostgreSQL role matrix

All names below are proposed names, not existing roles. Every service login would be provisioned separately, would have no membership in owner roles, and would be `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT`. Exact connection authentication and secret custody are unresolved.

| Candidate role | Login | Allowed capability | Explicitly denied |
|---|---:|---|---|
| `genx_schema_owner` | No | Own schemas and tables; apply controlled migrations | Runtime connections, application traffic, recovery requests |
| `genx_recovery_function_owner` | No | Own only the narrow recovery routine; receive the minimum column/table privileges that routine needs | Table ownership, superuser, `BYPASSRLS`, login, broad DDL |
| `genx_api_runtime` | Yes | Normal API operations through separately reviewed storage routines | Direct recovery-table mutation; recovery-function execution; grant/evidence issuance |
| `genx_outbox_worker` | Yes | Execute only approved claim, failure and acknowledgement routines | Direct table mutation; manual requeue; authorization/evidence issuance |
| `genx_recovery_executor` | Yes | Execute the single protected requeue routine | Direct `INSERT`/`UPDATE`/`DELETE` on outbox, grants, evidence and audit tables |
| `genx_recovery_authority` | Yes | Insert scoped one-time authorization grants; revoke grants under its approved policy | Outbox mutation; receipt-evidence issuance; table ownership |
| `genx_receiver_evidence_issuer` | Yes | Insert independently verified, event-bound receiver-evidence records | Outbox mutation; operator-grant issuance; audit rewrite |
| `genx_audit_reader` | Yes | Read approved audit views | Base-table writes; grant/evidence issuance; recovery execution |

A database administrator or superuser remains outside this application boundary. PostgreSQL superusers and roles with `BYPASSRLS` bypass row-security policies; table owners normally bypass them unless row security is forced. The design must not place any runtime login in those categories. The system cannot claim to resist a compromised database superuser or host administrator.

### 3.3 Protected routine contract — candidate only

A possible routine name is `genx_private.requeue_quarantined_event`. Its exact signature is deliberately not fixed before D-22 approval. It should accept opaque identifiers for a one-time authorization grant and receiver-evidence record, not caller assertions such as `authorized=true`, `tenant_id` alone, raw `receipt_state`, or an unverified `operator_id`.

The routine must, within one transaction:

- Lock the one-time grant and evidence rows against concurrent consumption.
- Require the grant to be unexpired, unrevoked, unused, and bound to the exact actor, tenant, event, source and receiver.
- Require independently issued receiver evidence to be fresh, unrevoked, unused and bound to the same event, tenant, source and receiver.
- Join `genx_reference_outbox` to `genx_reference_business_effects` and compare the stored tenant with the grant tenant; never trust a request tenant header.
- Compare the current `genx_reference_event_sources` binding to the receiver-evidence binding.
- Require the current outbox state to be `dead_letter`; refuse delivered, missing, stale, or already transitioned events without disclosing cross-tenant existence.
- Atomically consume both one-time records, transition only `dead_letter` to `pending`, clear retry/lease fields, and append an audit row with grant/evidence identifiers and digests.
- Never set `delivered`; only the existing independently acknowledged delivery path may do that.
- Return a non-disclosing result for unknown, cross-tenant, expired, revoked, mismatched and already-consumed requests.

The function owner should be a non-login role that does **not** own the underlying tables and does not have `BYPASSRLS`. Grant it only the exact reads, column updates and audit inserts required by the routine. The recovery executor gets only `EXECUTE` on this one routine. The identity authority and receiver-evidence issuer get only their respective insert/revocation capabilities.

A stored routine is not automatically safe merely because it uses `SECURITY DEFINER`. PostgreSQL's guidance requires a trusted fixed `search_path` that excludes schemas writable by untrusted users, and warns that newly created functions grant `EXECUTE` to `PUBLIC` by default. The candidate therefore requires schema-qualified object names, a fixed safe search path, no untrusted schema creation, and revocation of public execution in the same transaction that creates the function. See [PostgreSQL 16 — CREATE FUNCTION](https://www.postgresql.org/docs/16/sql-createfunction.html).

### 3.4 RLS and database privilege interaction

RLS is defence in depth, not the primary authorization decision for recovery:

- Enable it only on tenant-bearing tables after the tenant ownership model and policies are approved.
- A table with RLS enabled and no applicable policy defaults to deny ordinary access.
- Superusers and roles with `BYPASSRLS` always bypass RLS; table owners normally bypass unless `FORCE ROW LEVEL SECURITY` is applied.
- A `SECURITY DEFINER` routine executes as its function owner. Therefore `current_user` inside the routine is the function owner, not the human operator. Human actor and tenant authority must come from the independently issued, transactionally checked grant—not a caller-controlled session variable or custom setting.
- Explicit SQL privilege revocation is still required. RLS does not remove a role's table ownership, superuser power, or broad object privileges.

See [PostgreSQL 16 — Row Security Policies](https://www.postgresql.org/docs/16/ddl-rowsecurity.html), [Role Attributes](https://www.postgresql.org/docs/16/role-attributes.html), and [Privileges](https://www.postgresql.org/docs/16/ddl-priv.html).

## 4. Alternatives and recommendation

| Option | Assessment | Disposition |
|---|---|---|
| Python wrapper/subclass only | Already falsified by Mission 221 inherited and base-qualified method calls | Reject as a security boundary |
| RLS only | Does not block superusers, `BYPASSRLS`, table owners by default, or direct DML where policies are absent | Reject as the sole control |
| Separate recovery service with its own database | Stronger operational separation, but cross-database atomicity between the sender outbox, grant consumption and audit becomes a distributed workflow requiring its own durable command protocol | Retain as a higher-isolation alternative |
| Dedicated recovery service plus narrowly granted database routine | One transactional boundary for event, grant, evidence consumption and audit; runtime credentials cannot directly mutate protected tables | **Preferred candidate**, conditional on independent issuer trust and maintainer approval |
| Shared superuser connection with application checks | Reproduces the current laboratory limitation | Reject for any protected deployment |

The preferred candidate is a **database-enforced narrow transition backed by independently issued authorization and receiver evidence**. The routine is the last enforcement point, not the source of human identity. If the identity authority and receiver verifier are not independently provisioned and protected, the design must be described as a trusted-service assumption, not cryptographic independence.

## 5. Threat and residual-risk matrix

| Compromise or failure | Expected protection in the candidate | Residual risk |
|---|---|---|
| Ordinary API runtime compromised | No direct requeue DML and no recovery-routine execution | Other API permissions remain within their separately approved scope |
| Outbox worker compromised | Can claim/ack only through narrow worker routines; cannot mint grants | Can disrupt delivery or consume worker capacity |
| Recovery executor compromised | Cannot directly alter tables or create authorization/evidence records; cannot act without matching unused grant and evidence | Can consume a valid grant if it obtains its opaque token; short lifetime, one-use and revocation are required |
| Identity authority compromised | Separate issuer role limits it to grant issuance/revocation | It can create false operator grants; this is a critical trust-root compromise |
| Receiver evidence issuer compromised | Separate issuer role limits it to evidence issuance | It can fabricate receiver evidence; independent key custody and monitoring remain necessary |
| Runtime login inherits owner or issuer role | Must be prevented and tested through role-membership inspection | A mistaken role grant can collapse the boundary |
| Unsafe `SECURITY DEFINER` routine | Fixed search path, schema qualification, narrow owner grants, no public execution | A defect in the privileged routine remains high impact |
| Database superuser or host compromised | No claim of protection | Superuser can alter roles, functions, data, policies and audit history |
| Database clock rollback | Database expiry check fails only under the assumed clock semantics | D-22-C still needs an independently approved time and failure policy |
| Key rotation or revocation | Grant/evidence records identify issuer and key epoch; revocation blocks unused items | Historical validity and post-incident audit policy remain unresolved |
| Replayed grant or receipt | Single-use transactional consumption and durable unique identifiers | Restore/backup rollback and evidence retention must be tested |
| Tenant/event/source substitution | Stored grant, business effect and source binding must match exactly | Two-tenant acceptance remains untested and blocked pending D-22 approval |

## 6. Future verification matrix — not executed in Mission 222

The following tests are proposed acceptance criteria. All remain `not-run-pending-maintainer`; no role prototype or two-tenant service test is claimed.

1. **Role inventory:** Verify every runtime login has no superuser, create-role, create-database, replication, `BYPASSRLS`, owner membership or unintended inherited privileges.
2. **API denial:** Direct `UPDATE`/ `DELETE` on quarantine, grants, receiver evidence and review audit must fail; the API role cannot execute the recovery routine.
3. **Worker denial:** Worker can execute only claim/failure/acknowledgement routines and cannot requeue or mint evidence.
4. **Recovery executor denial:** Executor cannot directly select or mutate protected base tables, issue grants, issue evidence, alter functions, or execute unrelated privileged functions.
5. **Authority separation:** Identity authority can issue/revoke grants but cannot update the outbox or issue receiver evidence; receiver verifier can issue evidence but cannot mint operator grants or update the outbox.
6. **Function ACL:** `PUBLIC` cannot execute the routine; only the recovery executor can; function owner is `NOLOGIN`, not table owner, not superuser, and not `BYPASSRLS`.
7. **Function hardening:** Temporary-object shadowing, writable-schema shadowing, search-path mutation, default function grants, role-membership escalation and unintended default privileges are negative tests.
8. **Atomicity:** Simulated failure at every step leaves grant, evidence, outbox and audit unchanged; successful requeue consumes grant/evidence and creates exactly one audit record.
9. **One-time semantics:** Concurrent duplicate execution, expired grant, revoked grant, consumed grant, stale evidence, replayed evidence, mismatched actor/event/source/receiver and non-quarantined state all fail without state change.
10. **Delivery separation:** Requeue never sets `delivered`; a fresh receiver acknowledgement remains required.
11. **Independent readback:** Read-only audit role can verify the exact grant/evidence digests and outcome but cannot modify them.
12. **Two-tenant proof:** Only after explicit maintainer approval, test colliding logical event identifiers, wrong-tenant grant, wrong-tenant receiver evidence, cross-tenant counts and non-disclosure with independently provisioned principals and independent after-state readback.
13. **Break-glass proof:** Document the database administrator boundary, alerting, credential custody, restore procedure and external audit checkpoint; do not claim protection against a compromised superuser.

## 7. Decision gates and implementation sequence

| Stage | Status | Exit condition |
|---|---|---|
| 0 — Source and role-configuration evidence | **Completed by Mission 222** | Correct classification of the superuser test principal; source-backed role and schema inventory |
| 1 — D-22-A through D-22-E authority decision | **Blocked: maintainer approval required** | Explicit choices for identity/enrollment, receiver key custody, time, audit witness and legacy-path policy |
| 2 — Isolated least-privilege PostgreSQL prototype | **Blocked pending Stage 1** | Approved role matrix and routine semantics; non-superuser role tests on disposable databases |
| 3 — Independent issuer and two-tenant protected shadow test | **Blocked pending Stage 2 and explicit tenant-policy approval** | Independently provisioned identities, receiver evidence, cross-tenant negative tests and after-state readback |
| 4 — Cutover and legacy-path retirement | **Blocked pending Stage 3 and compatibility approval** | Complete caller inventory, rollback that preserves protection, historical audit classification and external witness policy |

A passing candidate validator is not an approval. A role prototype is not a production security certification. No stage advances automatically because the previous stage's static tests pass.

## 8. Mission 222 deliverables and explicit non-claims

- This architecture dossier and its machine-readable candidate fixture.
- A source validator that confirms the CI superuser configuration, shared reference DSN lineage, and absence of role/grant/RLS enforcement in the current reference migrations.
- Mutation tests that prevent the candidate from silently claiming approval, implementation, role proof, two-tenant proof or normative change.
- Static workflow integration so the evidence classification remains checked.

**Not delivered:** database roles, grants, security-definer routines, RLS policies, production service, credential issuer, receiver trust root, two-tenant tests, schema migrations, runtime code changes, or an approved D-22 decision.

**Conclusion:** The next engineering step is no longer “add a stronger Python guard.” It is to obtain maintainer approval for the trust model, then prototype an independently provisioned, least-privilege database boundary in disposable infrastructure. Until then, the current recovery modules remain experimental reference code.

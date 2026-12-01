#!/usr/bin/env python3
"""Mission 222: validate the deferred protected-recovery architecture candidate.

This is source/governance evidence only. It does not create database roles,
prove role privileges, execute recovery, or approve Decision 22.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "docs/assessment/fixtures/mission222_d22_protected_recovery_boundary_candidate.json"
WORKFLOW = ROOT / ".github/workflows/genx-persistent-idempotency.yml"
MIGRATIONS = tuple(
    f"migrations/{name}" for name in (
        "0001_idempotency_state.sql",
        "0002_reference_transactional_outbox.sql",
        "0003_reference_receiver_inbox.sql",
        "0004_reference_outbox_recovery.sql",
        "0005_reference_receipt_evidence.sql",
        "0006_reference_receipt_provenance.sql",
    )
)
SOURCE_REFERENCES = (
    "docs/governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md",
    "docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md",
    "docs/assessment/BRAPI-GENX-MISSION-219-TRUST-KEY-CLOCK-THREAT-MODEL.md",
    "docs/assessment/BRAPI-GENX-MISSION-220-D22-RECOVERY-TRANSITION-DECISION-PACKAGE.md",
    "docs/assessment/BRAPI-GENX-MISSION-221-RECOVERY-REACHABILITY-NEGATIVE-EVIDENCE.md",
    ".github/workflows/genx-persistent-idempotency.yml",
    *MIGRATIONS,
    "src/brapi_genx/reference_outbox.py",
    "src/brapi_genx/reference_recovery.py",
    "src/brapi_genx/reference_receipt_evidence.py",
    "src/brapi_genx/reference_provenance_review.py",
    "src/brapi_genx/reference_trust_review.py",
    "tests/test_reference_reachability_postgres.py",
)
FIXED = {
    "schemaVersion": 1,
    "recordType": "genx-d22-protected-recovery-boundary-candidate",
    "decisionId": "D-22",
    "status": "draft-not-authorized",
    "evidenceClass": "architecture-proposal-only",
    "runtimeProof": "absent",
    "databaseRoleProof": "absent",
    "twoTenantProof": "not-run-pending-maintainer",
    "externalConformance": "absent",
    "normativeChange": False,
    "ownerDecisionRequired": True,
    "baselineCommit": "7e39cb4cdb77bc3b9183f7f199562291501f3dd0",
    "scope": "reference-recovery-boundary-design-only",
    "testStatus": "not-run-pending-maintainer",
}
ROLE_NAMES = (
    "genx_schema_owner",
    "genx_recovery_function_owner",
    "genx_api_runtime",
    "genx_outbox_worker",
    "genx_recovery_executor",
    "genx_recovery_authority",
    "genx_receiver_evidence_issuer",
    "genx_audit_reader",
)
ROLE_LOGIN = {
    "genx_schema_owner": False,
    "genx_recovery_function_owner": False,
    "genx_api_runtime": True,
    "genx_outbox_worker": True,
    "genx_recovery_executor": True,
    "genx_recovery_authority": True,
    "genx_receiver_evidence_issuer": True,
    "genx_audit_reader": True,
}
ROLE_TABLE_OWNER = {
    "genx_schema_owner": True,
    "genx_recovery_function_owner": False,
    "genx_api_runtime": False,
    "genx_outbox_worker": False,
    "genx_recovery_executor": False,
    "genx_recovery_authority": False,
    "genx_receiver_evidence_issuer": False,
    "genx_audit_reader": False,
}
ROLE_DML = {
    "genx_schema_owner": "migration-only",
    "genx_recovery_function_owner": "minimum-routine-grants-only",
    "genx_api_runtime": "no-recovery-table-dml",
    "genx_outbox_worker": "no-direct-table-dml",
    "genx_recovery_executor": "no-direct-table-dml",
    "genx_recovery_authority": "grant-table-insert-and-revoke-only",
    "genx_receiver_evidence_issuer": "evidence-table-insert-only",
    "genx_audit_reader": "read-only-audit-view"
}
FINDINGS = (
    ("F-01", "ci_sender_principal_is_postgres_container_superuser",
     ".github/workflows/genx-persistent-idempotency.yml"),
    ("F-02", "reference_recovery_classes_share_sender_test_dsn",
     "src/brapi_genx/reference_outbox.py"),
    ("F-03", "reference_migrations_have_no_role_grant_or_rls_enforcement",
     "migrations/0001_idempotency_state.sql"),
    ("F-04", "outbox_tenant_ownership_is_resolved_through_business_effect",
     "migrations/0002_reference_transactional_outbox.sql"),
    ("F-05", "source_binding_is_not_an_independent_tenant_identity_registry",
     "migrations/0006_reference_receipt_provenance.sql"),
    ("F-06", "review_audit_is_not_database_enforced_append_only",
     "migrations/0004_reference_outbox_recovery.sql"),
)
DENIED_DDL = re.compile(
    r"(?im)^\s*(?:CREATE\s+(?:ROLE|USER)|GRANT\b|REVOKE\b|"
    r"ALTER\s+DEFAULT\s+PRIVILEGES\b|CREATE\s+POLICY\b|"
    r"ALTER\s+TABLE\b[^;]*\bENABLE\s+ROW\s+LEVEL\s+SECURITY\b|"
    r"CREATE\s+TRIGGER\b)"
)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON property: " + key)
        result[key] = value
    return result


def load_candidate(path=FIXTURE):
    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=_unique_pairs,
    )


def validate_candidate(document):
    if type(document) is not dict:
        raise ValueError("candidate root must be an object")
    for name, value in FIXED.items():
        got = document.get(name)
        if type(got) is not type(value) or got != value:
            raise ValueError("candidate cannot claim approval or proof: " + name)
    if document.get("sourceReferences") != list(SOURCE_REFERENCES):
        raise ValueError("source reference inventory changed")
    findings = document.get("evidenceFindings")
    if type(findings) is not list or len(findings) != len(FINDINGS):
        raise ValueError("current-state evidence inventory incomplete")
    for found, expected in zip(findings, FINDINGS):
        if type(found) is not dict or set(found) != {"id", "claim", "source", "status"}:
            raise ValueError("evidence finding shape changed")
        if (found["id"], found["claim"], found["source"], found["status"]) != (
                *expected, "source-confirmed"):
            raise ValueError("evidence finding drift: " + expected[0])

    roles = document.get("roles")
    if type(roles) is not list or tuple(x.get("name") for x in roles) != ROLE_NAMES:
        raise ValueError("candidate database role inventory changed")
    role_fields = {
        "name", "login", "superuser", "createdb", "createrole",
        "replication", "bypassRls", "noinherit", "tableOwner",
        "runtimeUse", "directDml", "ownerRoleMemberships",
    }
    for role in roles:
        if type(role) is not dict or set(role) != role_fields:
            raise ValueError("candidate role fields changed")
        name = role["name"]
        for field in ("superuser", "createdb", "createrole", "replication", "bypassRls"):
            if role[field] is not False:
                raise ValueError("candidate role must not gain privileged attribute: "
                                 + name + "/" + field)
        if role["noinherit"] is not True:
            raise ValueError("candidate role must remain NOINHERIT: " + name)
        if role["ownerRoleMemberships"] != []:
            raise ValueError("runtime role membership in owner roles is forbidden: " + name)
        if role["login"] is not ROLE_LOGIN[name]:
            raise ValueError("role login status changed: " + name)
        if role["tableOwner"] is not ROLE_TABLE_OWNER[name]:
            raise ValueError("table ownership changed: " + name)
        if role["runtimeUse"] is not ROLE_LOGIN[name]:
            raise ValueError("runtime use status changed: " + name)
        if role["directDml"] != ROLE_DML[name]:
            raise ValueError("role direct-DML boundary changed: " + name)


    proc = document.get("procedure")
    if type(proc) is not dict:
        raise ValueError("missing protected routine candidate")
    required = {
        "status": "candidate-only",
        "securityMode": "SECURITY DEFINER",
        "ownerRole": "genx_recovery_function_owner",
        "ownerNoLogin": True,
        "ownerNotTableOwner": True,
        "ownerNoBypassRls": True,
        "fixedSafeSearchPath": True,
        "schemaQualifiedObjects": True,
        "revokePublicExecuteInCreationTransaction": True,
        "executeGrantedOnlyTo": "genx_recovery_executor",
        "requiresIndependentAuthorizationGrant": True,
        "requiresIndependentReceiverEvidence": True,
        "singleUseConsumptionAtomic": True,
        "tenantDerivedFromStoredBusinessEffect": True,
        "sourceReceiverBindingCompared": True,
        "deadLetterStateRequired": True,
        "setsDelivered": False,
    }
    for key, value in required.items():
        if type(proc.get(key)) is not type(value) or proc[key] != value:
            raise ValueError("protected routine candidate weakened: " + key)
    if proc.get("mustNotAccept") != [
        "caller_authorized_boolean", "caller_tenant_as_authority",
        "raw_receipt_state", "unverified_operator_identity",
        "session_guc_as_identity",
    ]:
        raise ValueError("untrusted caller assertions reintroduced")

    if [x.get("id") for x in document.get("alternatives", [])] != ["A", "B", "C", "D"]:
        raise ValueError("architecture alternatives incomplete")
    if document["alternatives"][-1].get("assessment") != "preferred-candidate-not-adopted":
        raise ValueError("preferred candidate cannot be represented as adopted")
    if document.get("testPlan") != [
        "runtime_role_attribute_and_membership_inventory",
        "api_direct_recovery_dml_denied",
        "worker_cannot_requeue_or_issue_evidence",
        "recovery_executor_execute_only",
        "identity_authority_cannot_mutate_outbox",
        "receiver_evidence_issuer_cannot_issue_operator_grants",
        "security_definer_acl_search_path_and_temp_shadowing",
        "atomic_grant_evidence_outbox_audit_transition",
        "expiry_revocation_replay_and_binding_mismatch",
        "requeue_never_marks_delivered",
        "read_only_audit_after_state",
        "two_tenant_collision_and_non_disclosure",
    ]:
        raise ValueError("future security acceptance matrix incomplete")
    gates = document.get("decisionGates")
    if type(gates) is not list or [x.get("id") for x in gates] != [
            "D-22-A", "D-22-B", "D-22-C", "D-22-D", "D-22-E"]:
        raise ValueError("maintainer decision gates incomplete")
    if any(x.get("ownerApproval") != "pending-maintainer" for x in gates):
        raise ValueError("only the maintainer may approve D-22")
    return True


def validate_sources(root=ROOT):
    root = Path(root)
    for rel in SOURCE_REFERENCES:
        if not (root / rel).is_file():
            raise ValueError("missing source evidence: " + rel)

    workflow = yaml.safe_load(
        (root / ".github/workflows/genx-persistent-idempotency.yml")
        .read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["real-postgresql-multiprocess"]
    pg = job["services"]["postgres"]["env"]
    env = job["env"]
    if pg.get("POSTGRES_USER") != "genx_test":
        raise ValueError("sender test bootstrap user changed; reassess superuser finding")
    if env.get("GENX_IDEMPOTENCY_DSN") != (
            "postgresql://genx_test:disposable-ci@127.0.0.1:5432/genx_idempotency_test"):
        raise ValueError("sender DSN no longer matches bootstrap principal")
    if env.get("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED") != "1":
        raise ValueError("sender test database isolation opt-in missing")

    migrations = []
    for rel in MIGRATIONS:
        sql = (root / rel).read_text(encoding="utf-8")
        if DENIED_DDL.search(sql):
            raise ValueError("unexpected role/grant/RLS/trigger enforcement in " + rel)
        migrations.append(sql)
    joined = "\n".join(migrations)
    if "tenant_id" in (root / "migrations/0002_reference_transactional_outbox.sql").read_text(
            encoding="utf-8").split("CREATE TABLE IF NOT EXISTS genx_reference_outbox", 1)[1]:
        raise ValueError("outbox tenant ownership changed; reassess evidence")
    if "tenant_id" not in (root / "migrations/0002_reference_transactional_outbox.sql").read_text(
            encoding="utf-8").split("CREATE TABLE IF NOT EXISTS genx_reference_business_effects", 1)[1].split(
                "CREATE TABLE IF NOT EXISTS genx_reference_outbox", 1)[0]:
        raise ValueError("business effect tenant identity missing; reassess join model")
    if "CREATE TABLE IF NOT EXISTS genx_reference_recovery_reviews" not in joined:
        raise ValueError("recovery review table source moved")
    if "CREATE TRIGGER" in joined.upper():
        raise ValueError("review append-only trigger now exists; reassess finding")

    outbox = (root / "src/brapi_genx/reference_outbox.py").read_text(encoding="utf-8")
    recovery = (root / "src/brapi_genx/reference_recovery.py").read_text(encoding="utf-8")
    evidence = (root / "src/brapi_genx/reference_receipt_evidence.py").read_text(
        encoding="utf-8")
    if ("GENX_IDEMPOTENCY_TEST_DATABASE_ISOLATED" not in outbox
            or "GENX_IDEMPOTENCY_DSN" not in outbox
            or "self.dsn = coordinator.store.dsn" not in recovery
            or "self.dsn = recovery.dsn" not in evidence):
        raise ValueError("reference sender DSN lineage changed; reassess role finding")
    return True


def main():
    try:
        candidate = load_candidate()
        validate_candidate(candidate)
        validate_sources()
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        print("FAIL: Mission 222 deferred boundary candidate: " + str(exc),
              file=sys.stderr)
        return 1
    print("PASS: Mission 222 source findings and least-privilege candidate remain "
          "draft-only; no database-role, runtime or two-tenant proof is claimed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

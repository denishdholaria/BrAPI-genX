#!/usr/bin/env python3
"""Mission 208: fail-closed security decision *candidate* governance validation.

This checks evidence classification and review completeness, never runtime
authentication, authorization, tenant isolation or external conformance.
"""
from __future__ import annotations

from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "docs" / "assessment" / "fixtures" / "mission208_d22_security_candidate.yaml"
EXPECTED_SOURCES = (
    "Specification/BrAPI-GenX/DECISIONS.md",
    "Specification/BrAPI-GenX/Core/ServerInfoV3/CAPABILITY-NEGOTIATION.md",
    "Specification/BrAPI-GenX/Core/ServerInfoV3/Schemas/ServerInfoV3.yaml",
    "docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md",
    "Scripts/genx_test_server.py",
)
EXPECTED_CASES = (
    ("AUTH-01", "authentication", "missing credentials on protected operation", "reject-invalid-authentication", "D-22"),
    ("AUTH-02", "authentication", "expired credential on protected operation", "reject-invalid-authentication", "D-22"),
    ("AUTH-03", "authentication", "untrusted issuer or audience", "reject-invalid-authentication", "D-22"),
    ("AUTH-04", "authentication", "invalid signature or wrong algorithm profile", "reject-invalid-authentication", "D-22"),
    ("AUTH-05", "identity", "missing tenant membership in otherwise valid credential", "deny-without-disclosure", "D-22"),
    ("AUTH-06", "identity", "client-supplied tenant or actor header disagrees with trusted context", "no-identity-header-trust", "D-22"),
    ("AUTH-07", "identity", "same user belongs to multiple organizations", "require-explicit-tenant-selection", "D-22"),
    ("AUTH-08", "tenancy", "organization A principal requests organization B record", "deny-without-disclosure", "D-22"),
    ("AUTH-09", "tenancy", "same numeric record identifier in two organizations", "isolate-by-tenant", "D-22"),
    ("AUTH-10", "tenancy", "cross-organization collection count or page", "deny-cross-tenant-data", "D-22"),
    ("AUTH-11", "authorization", "valid token with required scope but no organization membership", "deny-without-disclosure", "D-22"),
    ("AUTH-12", "authorization", "organization member without operation permission", "deny-without-disclosure", "D-22"),
    ("AUTH-13", "authorization", "operation permission but no object-level permission", "deny-without-disclosure", "D-22"),
    ("AUTH-14", "authorization", "membership or role revoked after credential issuance", "recheck-current-authority", "D-22"),
    ("AUTH-15", "delegation", "service calls on behalf of user without explicit actor binding", "require-explicit-delegation", "D-22"),
    ("AUTH-16", "advertisement", "capability scope absent, blank or duplicated", "no-permission-inference", "D-22"),
    ("AUTH-17", "advertisement", "authentication profile none or missing oidc", "no-security-proof-from-advertisement", "D-22"),
    ("AUTH-18", "advertisement", "issued identity scopes differ from capability required scopes", "require-explicit-scope-mapping", "D-22"),
    ("AUTH-19", "replay", "stored result requested after operation or result permission revoked", "fresh-operation-and-result-authorization", "D-24"),
    ("AUTH-20", "replay", "same idempotency key across different tenants and principals", "no-cross-namespace-disclosure", "D-24"),
    ("AUTH-21", "replay", "caller possesses a key but is not authorized for its result", "key-is-not-access-grant", "D-24"),
    ("AUTH-22", "replay", "stored response is expired or withheld while replay attempted", "no-unauthorized-result-disclosure", "D-24"),
)
KEYS = frozenset(("schemaVersion", "recordType", "decisionId", "status",
    "evidenceClass", "runtimeProof", "externalConformance", "normativeChange",
    "ownerDecisionRequired", "baselineCommit", "sourceReferences",
    "caseSemantics", "scenarios"))
CASE_KEYS = frozenset(("id", "dimension", "condition",
                      "candidateExpectedOutcome", "basis"))


class UniqueLoader(yaml.SafeLoader):
    """Reject silently overwritten keys in candidate policy fixtures."""


def _unique_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in result:
            raise ValueError(f"repeated or non-string YAML property: {key!r}")
        result[key] = loader.construct_object(value_node)
    return result


UniqueLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def load_candidate(path=CANDIDATE):
    return yaml.load(Path(path).read_text(encoding="utf-8"), Loader=UniqueLoader)


def validate_candidate(document):
    if not isinstance(document, dict) or set(document) != KEYS:
        raise ValueError("candidate root fields must exactly match the draft contract")
    fixed = {
        "schemaVersion": 1,
        "recordType": "genx-security-boundary-candidate",
        "decisionId": "D-22",
        "status": "draft-not-authorized",
        "evidenceClass": "proposed-security-test-plan",
        "runtimeProof": "absent",
        "externalConformance": "absent",
        "normativeChange": False,
        "ownerDecisionRequired": True,
        "baselineCommit": "418f7d088095195e61816e3c523d69dbeebf8101",
        "caseSemantics": "Expected outcomes are proposals, not observed HTTP responses or conformance results.",
    }
    for key, expected in fixed.items():
        got = document[key]
        if type(got) is not type(expected) or got != expected:
            raise ValueError(f"candidate {key} cannot claim approval or evidence")
    if document["sourceReferences"] != list(EXPECTED_SOURCES):
        raise ValueError("security candidate source references changed")
    cases = document["scenarios"]
    if not isinstance(cases, list) or len(cases) != len(EXPECTED_CASES):
        raise ValueError("security candidate scenario coverage is incomplete")
    for index, (case, expected) in enumerate(zip(cases, EXPECTED_CASES)):
        if not isinstance(case, dict) or set(case) != CASE_KEYS:
            raise ValueError(f"security candidate scenario {index}: invalid fields")
        present = (case["id"], case["dimension"], case["condition"],
                   case["candidateExpectedOutcome"], case["basis"])
        if present != expected:
            raise ValueError(f"security candidate scenario {index}: unsupported alteration")
    return True


def validate_sources(root=ROOT):
    root = Path(root)
    def read(path):
        full = root / path
        if not full.is_file():
            raise ValueError(f"missing security evidence source: {path}")
        return full.read_text(encoding="utf-8")
    decisions = read(EXPECTED_SOURCES[0])
    negotiation = read(EXPECTED_SOURCES[1])
    schema = read(EXPECTED_SOURCES[2])
    approved = read(EXPECTED_SOURCES[3])
    server = read(EXPECTED_SOURCES[4])
    required = [
        (decisions, "D-22 remains deferred", "D-22 decision unresolved"),
        (negotiation, "Clients must not treat these descriptive strings as proof of enforcement", "advertisement is not enforcement"),
        (schema, "detailed scope semantics remain under review", "scope vocabulary unresolved"),
        (schema, "Scopes issued or required under this profile", "issued and required scope ambiguity"),
        (approved, "D-22 remains **open**", "approved D-24 does not ratify D-22"),
        (approved, "Every replay performs fresh authentication and authorization before disclosure", "D-24 fresh replay security"),
        (server, "In-memory state, no persistence, no authentication", "reference is not authenticated"),
        (server, "Bearer tokens are accepted and ignored", "reference bearer is not enforced"),
    ]
    for body, marker, message in required:
        if marker not in body:
            raise ValueError("security evidence drift: " + message)
    # The actual profile fixture is an advertisement and is not an auth test.
    fixture = read("Specification/BrAPI-GenX/Conformance/fixtures/serverinfov3.json")
    try:
        import json
        profiles = json.loads(fixture)["result"]["authProfiles"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid ServerInfoV3 fixture") from exc
    if not isinstance(profiles, list) or not any(
            isinstance(p, dict) and p.get("name") == "oidc" for p in profiles):
        raise ValueError("advertised OIDC profile evidence changed")
    return True


def main():
    try:
        validate_candidate(load_candidate())
        validate_sources()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"FAIL: D-22 candidate guard: {exc}", file=sys.stderr)
        raise SystemExit(1)
    print(f"PASS: {len(EXPECTED_CASES)} draft-only D-22/D-24 security scenarios "
          "source-linked; no deployment, approval or authorization asserted")


if __name__ == "__main__":
    main()

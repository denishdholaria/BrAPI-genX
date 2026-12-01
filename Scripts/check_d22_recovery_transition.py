#!/usr/bin/env python3
"""Mission 220: draft-only Decision 22 recovery transition evidence guard.

This validates source inventory and proposed decision semantics. It does NOT
prove security, authorize a rollout, or supersede the maintainer's decisions.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "docs/assessment/fixtures/mission220_d22_recovery_transition_candidate.json"
DECISION_IDS = tuple("D-22-" + letter for letter in "ABCDE")
PHASE_IDS = ("inventory", "decision", "shadow", "cutover", "retirement")
ENTRYPOINTS = (
    ("src/brapi_genx/reference_recovery.py", "ReferenceRecovery", "operator_review", "legacy-raw", "callable"),
    ("src/brapi_genx/reference_receipt_evidence.py", "ReferenceReceiptEvidence", "operator_review_verified", "legacy-content-scoped", "callable"),
    ("src/brapi_genx/reference_provenance_review.py", "ReferenceProvenanceReview", "bind_source", "legacy-enrollment", "callable"),
    ("src/brapi_genx/reference_provenance_review.py", "ReferenceProvenanceReview", "operator_review_attested", "legacy-signed-claim", "callable"),
    ("src/brapi_genx/reference_trust_review.py", "ReferenceTrustBoundaryReview", "bind_source", "guarded-enrollment-experiment", "callable"),
    ("src/brapi_genx/reference_trust_review.py", "ReferenceTrustBoundaryReview", "operator_review_attested", "guarded-legacy-method-rejection", "raises"),
    ("src/brapi_genx/reference_trust_review.py", "ReferenceTrustBoundaryReview", "operator_review_guarded", "guarded-review-experiment", "callable"),
)
ENTRYPOINT_FIELDS = {"path", "ownerClass", "method", "level", "access", "candidateDisposition", "nonGuarantee"}
ROOT_FIELDS = {"schemaVersion", "recordType", "decisionId", "status",
               "evidenceClass", "runtimeProof", "externalConformance",
               "normativeChange", "ownerDecisionRequired", "baselineCommit",
               "scope", "caseSemantics", "sourceReferences", "decisions",
               "entrypoints", "phases"}
DECISION_FIELDS = {"id", "topic", "preferredOption", "alternativeOptions",
                   "ownerApproval", "requiredEvidence", "deploymentCondition",
                   "rollbackHazard", "unresolvedGuarantee"}
PHASE_FIELDS = {"id", "status", "entryRequirement", "exitEvidence"}
EXPECTED_SOURCES = (
    "Specification/BrAPI-GenX/DECISIONS.md",
    "docs/governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md",
    "docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md",
    "docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md",
    "docs/assessment/fixtures/mission208_d22_security_candidate.yaml",
    "docs/assessment/BRAPI-GENX-MISSION-219-TRUST-KEY-CLOCK-THREAT-MODEL.md",
    *tuple(dict.fromkeys(row[0] for row in ENTRYPOINTS)),
)


def no_duplicate_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON property: " + key)
        result[key] = value
    return result


def load_candidate(path=CANDIDATE):
    return json.loads(Path(path).read_text(encoding="utf-8"),
                      object_pairs_hook=no_duplicate_keys)


def _strings(values, minimum=1):
    return (type(values) is list and len(values) >= minimum
            and all(type(v) is str and bool(v.strip()) for v in values)
            and len(values) == len(set(values)))


def validate_candidate(document):
    if type(document) is not dict or set(document) != ROOT_FIELDS:
        raise ValueError("unexpected decision-packet fields")
    expected = {
        "schemaVersion": 1,
        "recordType": "genx-d22-recovery-transition-candidate",
        "decisionId": "D-22",
        "status": "draft-not-authorized",
        "evidenceClass": "governance-review-only",
        "runtimeProof": "absent",
        "externalConformance": "absent",
        "normativeChange": False,
        "ownerDecisionRequired": True,
        "baselineCommit": "dc527e34594f9cd01fceb5d9fa1e1301d4a85d7d",
        "scope": "disposable-reference-recovery-only",
        "caseSemantics": ("Proposed decisions and cutover gates are not adopted "
                          "guarantees, observed production tests, or approval."),
    }
    for name, value in expected.items():
        if type(document[name]) is not type(value) or document[name] != value:
            raise ValueError("unauthorized status/evidence alteration: " + name)
    if document["sourceReferences"] != list(EXPECTED_SOURCES):
        raise ValueError("source references must remain source-linked")
    decisions = document["decisions"]
    if type(decisions) is not list or len(decisions) != len(DECISION_IDS):
        raise ValueError("incomplete D-22 decision questions")
    for index, entry in enumerate(decisions):
        if type(entry) is not dict or set(entry) != DECISION_FIELDS:
            raise ValueError("decision row shape altered")
        if entry["id"] != DECISION_IDS[index] or entry["ownerApproval"] != "pending-maintainer":
            raise ValueError("unapproved D-22 decision or reordered question")
        for name in ("topic", "preferredOption", "deploymentCondition",
                     "rollbackHazard", "unresolvedGuarantee"):
            if type(entry[name]) is not str or not entry[name].strip():
                raise ValueError("missing decision rationale: " + name)
        if (not _strings(entry["alternativeOptions"], 2)
                or entry["preferredOption"] in entry["alternativeOptions"]
                or not _strings(entry["requiredEvidence"], 3)):
            raise ValueError("missing options or independent evidence")
    ep = document["entrypoints"]
    if type(ep) is not list or len(ep) != len(ENTRYPOINTS):
        raise ValueError("incomplete recovery entrypoint inventory")
    for found, expected in zip(ep, ENTRYPOINTS):
        if type(found) is not dict or set(found) != ENTRYPOINT_FIELDS:
            raise ValueError("invalid entrypoint fields")
        identity = tuple(found[k] for k in ("path", "ownerClass", "method",
                                             "level", "access"))
        if identity != expected:
            raise ValueError("missing/replaced recovery method or classification")
        desired_disposition = ("retain-test-only-denial" if found["access"] == "raises"
            else "optional-test-only" if found["level"].startswith("guarded")
            else "reference-only-until-approved-retirement")
        if (found["candidateDisposition"] != desired_disposition
                or type(found["nonGuarantee"]) is not str
                or not found["nonGuarantee"].strip()):
            raise ValueError("entrypoint migration assertion is not authorized")
    phases = document["phases"]
    if type(phases) is not list or len(phases) != len(PHASE_IDS):
        raise ValueError("missing cutover stage")
    for i, stage in enumerate(phases):
        if type(stage) is not dict or set(stage) != PHASE_FIELDS:
            raise ValueError("invalid transition stage")
        if (stage["id"] != PHASE_IDS[i]
                or stage["status"] != ("evidence-only" if i == 0
                                      else "blocked-pending-maintainer")
                or type(stage["entryRequirement"]) is not str
                or not stage["entryRequirement"].strip()
                or not _strings(stage["exitEvidence"], 3)):
            raise ValueError("unapproved deployment/retirement transition")
    return True


def _class_methods(root, path, owner):
    source = (root / path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=path)
    classes = [node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == owner]
    if len(classes) != 1:
        raise ValueError("reference class missing or duplicated: " + owner)
    methods = {node.name: node for node in classes[0].body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return classes[0], methods


def validate_sources(root=ROOT):
    root = Path(root)
    markers = {
        "Specification/BrAPI-GenX/DECISIONS.md": "D-22 remains deferred",
        "docs/governance/BRAPI-GENX-CLUSTER-1-APPROVED-DECISIONS.md": "D-22 remains **open**",
        "docs/governance/BRAPI-GENX-PROJECT-DECISION-AUTHORITY.md": "Final decision authority",
        "docs/assessment/BRAPI-GENX-MISSION-208-D22-SECURITY-BOUNDARY-DECISION-PACKET.md": "NON-NORMATIVE DRAFT",
        "docs/assessment/BRAPI-GENX-MISSION-219-TRUST-KEY-CLOCK-THREAT-MODEL.md": "D-22 remains deferred",
    }
    for path, marker in markers.items():
        if marker not in (root / path).read_text(encoding="utf-8"):
            raise ValueError("decision source drift: " + path)
    # A source-AST audit, not a dynamic call-graph or true authorization proof.
    for path, owner, method, level, access in ENTRYPOINTS:
        _, methods = _class_methods(root, path, owner)
        if method not in methods:
            raise ValueError("recovery entrypoint changed or missing: " + owner + "." + method)
        if access == "raises" and not any(
                isinstance(n, ast.Raise) for n in ast.walk(methods[method])):
            raise ValueError("guarded legacy-method rejection disappeared")
    # New manual review or enrollment methods MUST be inventoried before
    # anybody can claim this inventory complete.
    for path, owner in dict.fromkeys((entry[0], entry[1]) for entry in ENTRYPOINTS):
        _, methods = _class_methods(root, path, owner)
        observed = {name for name in methods if "review" in name or name == "bind_source"}
        expected = {entry[2] for entry in ENTRYPOINTS
                    if entry[0] == path and entry[1] == owner}
        if observed != expected:
            raise ValueError("uninventoried manual recovery access: " + owner)
    return True


def main():
    try:
        validate_candidate(load_candidate())
        validate_sources()
        from check_security_boundary_candidate import load_candidate as load208, validate_candidate as check208
        check208(load208())  # Preserve Mission 208 security-plan separation.
    except (OSError, ValueError, SyntaxError, json.JSONDecodeError) as exc:
        print("FAIL: draft D-22 transition inventory: " + str(exc), file=sys.stderr)
        return 1
    print("PASS: five deferred decisions, seven source-linked recovery entrypoints, "
          "five non-deployable stages; no ratified security or cutover")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

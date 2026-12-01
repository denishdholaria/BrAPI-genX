#!/usr/bin/env python3
"""Mission 221: source-limited legacy recovery reachability inventory.

AST-level evidence only: no trusted principal, runtime route, deployment,
call-graph completeness, or approved Decision 22 policy is established.
Database negative controls are in tests/test_reference_reachability_postgres.py.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "ReferenceRecovery": "src/brapi_genx/reference_recovery.py",
    "ReferenceReceiptEvidence": "src/brapi_genx/reference_receipt_evidence.py",
    "ReferenceProvenanceReview": "src/brapi_genx/reference_provenance_review.py",
    "ReferenceTrustBoundaryReview": "src/brapi_genx/reference_trust_review.py",
}
EXPECTED_BASES = {
    "ReferenceRecovery": (),
    "ReferenceReceiptEvidence": (),
    "ReferenceProvenanceReview": ("ReferenceReceiptEvidence",),
    "ReferenceTrustBoundaryReview": ("ReferenceProvenanceReview",),
}
# Stable source-defined resolution paths, NOT production entrypoint coverage.
EXPECTED_ROUTES = (
    ("guarded-override", "ReferenceTrustBoundaryReview", "operator_review_attested",
     "ReferenceTrustBoundaryReview", "denied-by-subclass"),
    ("inherited-content-only", "ReferenceTrustBoundaryReview", "operator_review_verified",
     "ReferenceReceiptEvidence", "legacy-callable"),
    ("base-qualified-signed-review", "ReferenceProvenanceReview", "operator_review_attested",
     "ReferenceProvenanceReview", "legacy-callable"),
    ("base-qualified-source-enrollment", "ReferenceProvenanceReview", "bind_source",
     "ReferenceProvenanceReview", "legacy-callable"),
    ("base-qualified-content-review", "ReferenceReceiptEvidence", "operator_review_verified",
     "ReferenceReceiptEvidence", "legacy-callable"),
    ("guarded-opt-in", "ReferenceTrustBoundaryReview", "operator_review_guarded",
     "ReferenceTrustBoundaryReview", "synthetic-approval-only"),
    ("separate-coordinator", "ReferenceRecovery", "operator_review",
     "ReferenceRecovery", "legacy-callable"),
)
EXPECTED_WITNESS = (
    ("ReferenceRecovery", "operator_review", "pending"),
    ("ReferenceReceiptEvidence", "operator_review_verified", "pending"),
    ("ReferenceProvenanceReview", "operator_review_attested", "pending"),
)


def _class_def(root: Path, class_name: str) -> ast.ClassDef:
    path = SOURCES[class_name]
    tree = ast.parse((root / path).read_text(encoding="utf-8"), filename=path)
    found = [n for n in tree.body
             if isinstance(n, ast.ClassDef) and n.name == class_name]
    if len(found) != 1:
        raise ValueError("source-defined recovery class missing/duplicate: " + class_name)
    return found[0]


def source_graph(root=ROOT) -> dict:
    """Resolve only the pinned reference-class hierarchy, never arbitrary code."""
    root = Path(root)
    definitions = {}
    for name in SOURCES:
        cls = _class_def(root, name)
        bases = []
        for base in cls.bases:
            if not isinstance(base, ast.Name):
                raise ValueError("unsupported recovery inheritance for " + name)
            bases.append(base.id)
        if tuple(bases) != EXPECTED_BASES[name]:
            raise ValueError("recovery base hierarchy drift: " + name)
        methods = {node.name: node for node in cls.body
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        definitions[name] = methods
    return definitions


def method_origin(class_name, method, definitions):
    """Single inheritance only, matches the known reference classes."""
    cls = class_name
    while True:
        if method in definitions[cls]:
            return cls
        bases = EXPECTED_BASES[cls]
        if not bases:
            return None
        cls = bases[0]


def _method_body_contains_string(method: ast.AST, text: str) -> bool:
    # String constants are used here to detect known SQL update-state branches.
    # This is a lexical AST witness, never proof that a branch can execute.
    return any(isinstance(n, ast.Constant)
               and isinstance(n.value, str) and text in n.value
               for n in ast.walk(method))


def build_inventory(root=ROOT) -> dict:
    definitions = source_graph(root)
    records = []
    for route_id, owner, method, expected_origin, outcome in EXPECTED_ROUTES:
        actual_origin = method_origin(owner, method, definitions)
        if actual_origin != expected_origin:
            raise ValueError("recovery method resolution drift: " + route_id)
        if route_id == "guarded-override":
            denied = any(isinstance(n, ast.Raise) for n in
                         ast.walk(definitions[actual_origin][method]))
            if not denied:
                raise ValueError("guarded direct legacy review rejection vanished")
        records.append({
            "routeId": route_id,
            "receiverClass": owner,
            "method": method,
            "definedIn": actual_origin,
            "sourcePath": SOURCES[actual_origin],
            "resolution": outcome,
        })
    for cls, method, state in EXPECTED_WITNESS:
        body = definitions[cls].get(method)
        if body is None or not _method_body_contains_string(body, "state='pending'"):
            raise ValueError("known legacy state-update witness changed: " + cls)
    # Ensure our registered paths have not drifted independently of the
    # broader Mission 220 source AST inventory and its D-22 deferral checks.
    import check_d22_recovery_transition as previous
    previous.validate_sources(root)
    return {
        "schemaVersion": 1,
        "evidenceClass": "reference-source-reachability-not-runtime-authz",
        "decisionId": "D-22",
        "status": "draft-unapproved",
        "runtimeProof": "absent",
        "productionCoverage": "unassessed",
        "routes": records,
        "negativeGuarantee": (
            "Subclass denial cannot prevent explicit base-class calls, "
            "inherited content review, independent raw coordinator use, "
            "or direct sender-database writes by a privileged database actor."),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="print source-limited evidence")
    args = parser.parse_args(argv)
    try:
        inventory = build_inventory()
    except (ValueError, OSError, SyntaxError) as exc:
        print("FAIL: source reachability evidence: " + str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(inventory, indent=2))
    else:
        print("PASS: seven source-defined recovery resolutions; inherited and "
              "base-qualified bypasses are NOT production authorization proof")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

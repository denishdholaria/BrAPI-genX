#!/usr/bin/env python3
"""Mission 207: fail-closed parity between the active probe registry, public
Conformance README, and hosted validation workflow.

Checks executable registered surface, not external interoperability or
production readiness. Intentionally rejects a stale README after future
probe additions until its active baseline is updated.
"""
from __future__ import annotations
import re
from pathlib import Path
import yaml
from checkGenXConformance import validate_probe_manifest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "Specification" / "BrAPI-GenX" / "Conformance" / "README.md"
PROBES = ROOT / "Specification" / "BrAPI-GenX" / "Conformance" / "probes.yaml"
WORKFLOW = ROOT / ".github" / "workflows" / "genx-static-conformance.yml"

REQUIRED_QUERY_HARDENING = tuple(f"L-{n:02d}" for n in range(29, 41))
DOCUMENTED_COVERAGE_STEPS = (
    "Scripts/test_model_query_compatibility_manifest.py",
    "Scripts/test_query_surface_compatibility_reference.py",
    "Scripts/test_model_pagination_reference.py",
    "Scripts/test_python_collection_pagination_manifest.py",
    "Scripts/test_python_collection_pagination_reference.py",
    "Scripts/verify_filtered_collection_source_integrity.py",
    "Scripts/verify_telemetry_boundary_source_integrity.py",
)
HOSTED_SCOPE = (
    "independent-runtime-differential:",
    "live-reference-conformance:",
    "static-conformance:",
    "--only L-29", "--only L-30", "--only L-31",
    "--only L-32", "--only L-33", "--only L-34",
    "--only L-35", "--only L-36", "--only L-37",
    "--only L-38", "--only L-39", "--only L-40",
)

def validate_parity(readme, probes, workflow):
    if not isinstance(readme, str) or not isinstance(workflow, str):
        raise ValueError("README and workflow must be readable text")
    if not isinstance(probes, list):
        raise ValueError("conformance probes must be a list")
    validate_probe_manifest(probes)
    tiers = {}
    for tier, prefix in (("static", "S"), ("live", "L")):
        selected = [p["id"] for p in probes if p["tier"] == tier]
        nums = sorted(int(pid[2:]) for pid in selected)
        if nums != list(range(1, len(nums) + 1)):
            raise ValueError(f"{tier} probe identifiers are not contiguous")
        tiers[tier] = {
            "count": len(nums),
            "first": f"{prefix}-01",
            "last": f"{prefix}-{max(nums):02d}",
        }
    static, live = tiers["static"], tiers["live"]
    total = static["count"] + live["count"]
    marker = (
        f"**Active registry: {total} probes — "
        f"{static['count']} static ({static['first']}…{static['last']}) and "
        f"{live['count']} live ({live['first']}…{live['last']}).**"
    )
    if marker not in readme:
        raise ValueError("README active probe summary does not match manifest")
    for tier, info in tiers.items():
        expected = f"| `{tier}` ({info['first']}…{info['last']}) |"
        if expected not in readme:
            raise ValueError(f"README {tier} probe tier is stale")
    # The current document explicitly distinguishes retired historical naming
    # from today's registered query-validation probe L-29.
    if "L-29 is now registered" not in readme:
        raise ValueError("README must distinguish active L-29 from archival use")
    active = {p["id"] for p in probes}
    if not set(REQUIRED_QUERY_HARDENING) <= active:
        raise ValueError("required hardening probe is not registered")
    if not all(pid + " (" in readme for pid in REQUIRED_QUERY_HARDENING):
        raise ValueError("README query-hardening evidence index is incomplete")
    if "python Scripts/check_conformance_documentation_parity.py" not in readme:
        raise ValueError("README does not document the executable parity guard")
    for expected in DOCUMENTED_COVERAGE_STEPS:
        if expected not in workflow:
            raise ValueError(f"required reference evidence not hosted: {expected}")
    for expected in HOSTED_SCOPE:
        if expected not in workflow:
            raise ValueError(f"required hosted probe or execution tier missing: {expected}")
    for expected in (
            "run: python Scripts/check_conformance_documentation_parity.py",
            "run: python Scripts/test_conformance_documentation_parity.py"):
        if expected not in workflow:
            raise ValueError(f"documentation parity check not mandatory: {expected}")
    return {"registered": total,
            "static": static["count"], "live": live["count"],
            "query_hardening": len(REQUIRED_QUERY_HARDENING)}

def main():
    root = yaml.safe_load(PROBES.read_text(encoding="utf-8"))
    result = validate_parity(
        README.read_text(encoding="utf-8"),
        root.get("probes") if isinstance(root, dict) else None,
        WORKFLOW.read_text(encoding="utf-8"))
    print("PASS: Conformance documentation and hosted evidence parity — "
          f"{result['registered']} probes ({result['static']} static, "
          f"{result['live']} live); "
          f"{result['query_hardening']} query-hardening controls")

if __name__ == "__main__":
    main()

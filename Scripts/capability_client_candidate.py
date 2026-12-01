#!/usr/bin/env python3
"""Non-normative D-21/D-23 client-side negotiation *preview*.

No network requests, credential parsing, authentication, authorization or route
discovery. A successful preview only indicates that an independently trusted
local operation contract matches the server's explicit advertisement.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NegotiationPreview:
    can_attempt: bool
    reason: str
    trusted_operations: tuple[tuple[str, str, str], ...] = ()


def _tokens(values: object) -> bool:
    return (
        type(values) is list
        and bool(values)
        and all(type(x) is str and x != "" and x == x.strip() for x in values)
        and len(set(values)) == len(values)
    )


def preview_capability(
    document: object,
    capability: str,
    version: str,
    operation_ids: tuple[str, ...],
    trusted_catalog: dict,
    *,
    job_type: str | None = None,
    trusted_job_types: tuple[str, ...] = (),
) -> NegotiationPreview:
    """Propose a route match; NEVER infer permission to invoke or replay it.

    trusted_catalog is caller-owned: {capability: {version:
        {operation_id: (HTTP_method, full_GenX_route_template)}}}.
    It MUST be assembled from a separately trusted versioned contract, not
    copied from the untrusted server advertisement or its scope list.
    """
    def deny(reason: str) -> NegotiationPreview:
        return NegotiationPreview(False, reason)

    if (
        type(capability) is not str or not capability
        or type(version) is not str or not version
        or type(operation_ids) is not tuple or not _tokens(list(operation_ids))
        or type(trusted_catalog) is not dict
    ):
        return deny("invalid-client-request")
    versions = trusted_catalog.get(capability)
    known = versions.get(version) if type(versions) is dict else None
    if type(known) is not dict:
        return deny("unknown-local-contract")
    if any(
        type(op_id) is not str
        or type(pair) is not tuple or len(pair) != 2
        or type(pair[0]) is not str or type(pair[1]) is not str
        for op_id, pair in known.items()
    ):
        return deny("invalid-local-contract")
    if not isinstance(document, dict) or not isinstance(document.get("result"), dict):
        return deny("invalid-envelope")
    result = document["result"]
    if not isinstance(result.get("calls"), list):
        return deny("invalid-envelope")
    if "capabilities" not in result:
        return deny("legacy-only")
    advertised = result["capabilities"]
    if type(advertised) is not list:
        return deny("invalid-capabilities")

    by_name = {}
    for item in advertised:
        if not isinstance(item, dict):
            return deny("invalid-capabilities")
        name = item.get("name")
        if type(name) is not str or not name or name != name.strip() or name in by_name:
            return deny("duplicate-or-invalid-capability")
        by_name[name] = item
    item = by_name.get(capability)
    if item is None:
        return deny("not-advertised")

    if not _tokens(item.get("versions")):
        return deny("invalid-version-tokens")
    if version not in item["versions"]:
        return deny("version-not-advertised")

    operations = item.get("operations")
    if operations is None:
        return deny("operation-map-absent")
    if type(operations) is not list or not operations:
        return deny("invalid-operation-map")

    methods = item.get("methods")
    if not _tokens(methods) or any(
        method not in ("GET", "POST", "PUT", "DELETE") for method in methods
    ):
        return deny("invalid-methods")

    actual = {}
    for entry in operations:
        if not isinstance(entry, dict):
            return deny("invalid-operation-map")
        method, route, identity = (
            entry.get("method"), entry.get("route"), entry.get("operationId")
        )
        if (
            type(method) is not str or method not in ("GET", "POST", "PUT", "DELETE")
            or type(route) is not str or not route.startswith("/genx/v1/")
            or "?" in route or "#" in route
            or type(identity) is not str or not identity or identity != identity.strip()
            or identity in actual
        ):
            return deny("invalid-operation-map")
        actual[identity] = (method, route)
        if identity in known and known[identity] != (method, route):
            return deny("route-or-method-mismatch")
    if set(methods) != {method for method, _ in actual.values()}:
        return deny("method-summary-mismatch")

    selected = []
    for identity in operation_ids:
        expected, offered = known.get(identity), actual.get(identity)
        if expected is None or offered is None:
            return deny("operation-not-agreed")
        if offered != expected:
            return deny("route-or-method-mismatch")
        # Return the *trusted* tuple, not any untrusted string from the server.
        selected.append((identity, expected[0], expected[1]))

    if job_type is not None:
        if capability != "jobs" or type(job_type) is not str or not job_type:
            return deny("invalid-job-request")
        offered = item.get("jobTypes")
        if not _tokens(offered):
            return deny("job-types-not-advertised")
        if job_type not in offered or job_type not in trusted_job_types:
            return deny("job-type-not-agreed")
    # Scope and authentication-profile advertisements are intentionally ignored:
    # they are never a basis for authorization (D-22 remains deferred).
    return NegotiationPreview(True, "advertised-contract-match-only", tuple(selected))

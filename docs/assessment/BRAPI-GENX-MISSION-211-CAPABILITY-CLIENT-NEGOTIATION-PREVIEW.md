# Mission 211 — Conservative capability-client negotiation preview

**Status:** NON-NORMATIVE, REVIEW-ONLY. D-21 and D-23 are **deferred**.
D-22 is **deferred** and unaffected. No approved wire-contract change.
**Source baseline:** `e4749ad3fe81e3788f4aab760f09026ceace656b`
(Mission 210 retention correction merged).

## Problem and evidence boundary

The checked-in ServerInfoV3 fixture advertises named capabilities, versions,
methods, scopes and authentication profiles but omits `operations[]` and
`jobs.jobTypes[]`. The registry separately contains experimental route and
job-type maps. Existing server-side mutation checks protect these prototype
mappings, but do not show what a conservative independent client may infer
when an advertisement is partial, malformed, or adversarial.

Two known sources of unsafe assumptions are:

1. A method summary (GET/POST/DELETE) or a capability name is **not** a route.
   `provenanceEnvelope` is an embedded contract, not an endpoint.
2. An advertised scope or authentication profile **does not** establish a
   caller's permissions. D-22 and fresh D-24 replay authorization cannot be
   replaced by client-side negotiation.

Sources:
- `Specification/BrAPI-GenX/DECISIONS.md` (deferred D-21/D-22/D-23; accepted D-24).
- `Specification/BrAPI-GenX/Core/ServerInfoV3/CAPABILITY-NEGOTIATION.md`.
- `Specification/BrAPI-GenX/Core/ServerInfoV3/Schemas/ServerInfoV3.yaml`.
- `Specification/BrAPI-GenX/Conformance/capability-registry.json`.
- `Specification/BrAPI-GenX/Conformance/fixtures/serverinfov3.json`.

## Executable, reversible candidate

`Scripts/capability_client_candidate.py` exposes
`preview_capability(document, capability, version, operation_ids, trusted_catalog, ...)`.

- The **caller** supplies a separately trusted local catalogue, keyed by
  capability/version/operation identifier with expected method and full route.
  Server claims are not used to construct that catalogue.
- Unknown capabilities are ignored; duplicate or malformed capability names
  invalidate the preview. Capability versions are exact, case-sensitive,
  opaque tokens. Neither lexical ordering nor semantic-version extrapolation
  is supported.
- The requested operation must appear both in the local catalogue and in an
  explicit, matching `operations[]` advertisement. Absent maps cannot be
  reconstructed from `methods[]`; unknown remote operations cannot expand
  the local allowlist. Mismatched route, method, duplicate operation identifier,
  invalid route template, or inconsistent method union blocks the preview.
- For a requested job type, `jobs.jobTypes[]` must be present and match an
  exact token in a **separate caller-owned allowed job-type list**.
  Neither an absent list nor an approximate name grants support.
- A legacy version 2.1 server-info document remains a legacy result. It is
  never interpreted as a GenX capability advertisement.
- The successful result is deliberately named `can_attempt`, **not**
  `authorized`, `supported_by_deployment`, or `conformant`. It contains
  only locally trusted operation tuples. No network request is sent, no key
  is replayed, and scopes and authentication profiles are never consulted.

The repository's ServerInfoV3 example currently yields
`operation-map-absent` when used with this conservative preview. This is
an expected and useful negative-control result: the fixture remains a valid
example of the earlier experimental draft, **not** proof of an approved
route map or of operations reachable on a deployed service.

## Candidate maintainer decision table (no implied approval)

| ID | Proposed rule | Alternative to review | Required evidence before ratification |
|---|---|---|---|
| D-21 | Explicit operation identifiers and full route templates; method summary non-authoritative; exact version tokens | Separate downloadable operation manifest or versioned discovery contract | Independent client/server trials; schema interoperability; operation ID stability and older-server fallback |
| D-21 | Unknown capabilities ignored; duplicate names and contradictory known operations fail closed | Ignore conflicting entries only at capability granularity | Cross-vendor malformed-advertisement tests and compatibility analysis |
| D-23 | Explicit exact `jobTypes[]` when a client needs discoverable job submission; missing list means no inferred type | Separate job-type registry/profile | Multiple-runtime job acceptance tests, token versioning and deprecation policy |
| D-22 | No permission inference from scope or auth-profile advertisement | Future approved scope and identity policy | Maintainer security policy and independently exercised authorization tests |

## Verification and hard limits

Run:

```sh
python Scripts/test_capability_client_candidate.py
python Scripts/test_capability_negotiation.py
python Scripts/test_v21_fallback_envelope.py
```

The new mutation suite covers known exact operations, unknown and duplicate
capabilities, version ambiguity, no operation map, route/method spoofing,
unknown operation identifiers, job-type mismatches, malformed envelopes, and
lack of scope-derived authorization. The hosted static-conformance workflow
runs the new suite and tests its inclusion in the workflow-scope guard.

**Claims not made:** No D-21/D-22/D-23 approval; no changes to any official
BrAPI version 2.1 contract, GenX normative schema, registered static/live probe
counts, deployed server authorization, D-24 replay authorization, independent
service certification, or external-effect exactly-once execution.

## Follow-on work

Obtain maintainer decisions on D-21/D-23 before introducing a normative
capability schema or claiming client interoperability. Independently exercise
D-22/D-24 security and external-effect coordination on a service with real
authentication and persisted side effects; the Mission 210 storage correction
does not close those requirements.

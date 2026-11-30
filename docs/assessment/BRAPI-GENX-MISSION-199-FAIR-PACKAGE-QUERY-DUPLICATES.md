# Mission 199 — FAIR Package collection duplicate scalar-query integrity

**Baseline:** `6ac8326ba1b97ffb8f1b69d5d31c1d175156ef2b`
(Mission 198 merged; the branch starts from this exact main commit).

## Confirmed defect
Experimental Python `GET /fair-packages` advertises four scalar query
parameters: `accessRights`, `license`, `page`, `pageSize`. The common
`_query()` helper discarded repeated decoded occurrences, silently selecting
the first nonempty value. Conflicting, equal, blank and encoded-name
duplicates were all accepted without an error.

## Bounded correction
`_package_list()` now parses query occurrences with
`keep_blank_values=True` and rejects duplicates of the four recognized
scalar names with HTTP 400. It preserves single-value behavior: filters
combine with AND, full source-backed metadata records are retained in
registration order, pagination is applied after filtering, default values
and existing single-number clamping remain, single empty keys remain
unspecified, and unknown-key handling is unchanged.

The generic parser, single-package retrieval and other collections remain
unchanged. The TypeScript reference does not implement this FAIR Package
collection; this mission does **not** claim cross-runtime parity.
The rule is limited to the experimental reference profile, and changes
no published schema or official BrAPI (Breeding Application Programming
Interface) version 2.1 contract. Authentication, rights enforcement,
embargo visibility and independent metadata-policy testing remain out of scope.

## Evidence
- New mandatory **L-34**: 16 exact negative request paths for conflicting,
  identical, empty and percent-encoded key-alias duplicates.
- `Scripts/test_fair_package_duplicate_query.py`: exact fail-closed probe
  manifest, mutation guards on each step and status-failure runner tests.
- `Scripts/test_fair_package_query_reference.py`: in-memory loopback Python
  reference with three complete registered records, positive filter, source
  retention, pagination, empty, decoded and unknown-key controls.
- Hosted static tests and explicit dedicated Python live L-34 are required.

## Release gate
All static conformance, full Python live checks, explicit L-34, existing
independent-runtime differential tests, and specification generation must
pass on the exact reviewed head. Reverify workflows on the merged main
commit before closing the mission.

Numeric precision, external security and remaining collection audits are
not resolved by this mission.

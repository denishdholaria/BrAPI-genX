# Mission 197 — Variable Terms duplicate scalar-query rejection

**Baseline:** `06635d0b2c253068d0b5704d7b2feded2713e41d`
(Mission 196 merged, post-merge checks successful).  
**Scope:** Experimental Python reference `GET /variable-terms` and
the corresponding executable live conformance profile only.

## Confirmed defect

The published experimental collection advertises five individually
scalar query keys: `variableDbId`, `ontologyDbId`, `status`, `page` and
`pageSize`. Filtering uses logical AND and pagination happens after
filtering. The Python reference used a generic `_query()` helper that
calls `parse_qs` and selects only the first decoded nonempty value of
each key. For example, `status=active&status=deprecated` silently
returned the `active` collection with an HTTP (Hypertext Transfer
Protocol) 200 response; equal duplicates and blank/encoded-name
duplicates were also accepted.

## Bounded correction

`_variable_term_list` now parses decoded multi-valued keys with
`keep_blank_values=True`, rejects two or more occurrences of any of
the five known scalar parameters with HTTP 400, and only then
collapses singly occurring keys to values. Equal repeats, conflicting
repeats, explicitly blank repeats and encoded-name aliases all reject.
One explicitly blank key is still treated as unspecified, as before.
Unknown keys keep their previous compatibility behavior.

The generic `_query()` helper is intentionally unchanged: other
collection handlers and single-item `GET /variable-terms/{variableDbId}`
are **not** silently included in this correction. The TypeScript
reference does not implement the Variable Terms collection, so this
mission makes **no cross-runtime parity claim**.

## Executable evidence

Mandatory live **L-32** registers 20 exact negative request paths.
Its fail-closed manifest validator rejects missing or weakened steps;
`Scripts/test_variable_term_duplicate_query.py` mutation-tests
every required method, path, status and actual runner rejection.

`Scripts/test_variable_term_query_reference.py` starts only a local
project-owned Python in-memory reference server, publishes three
fully sourced example versions and validates all 20 rejection cases
plus valid filters, AND combination, registration ordering,
pagination, percent-decoded single aliases, singly blank values and
unchanged handling of unrecognized keys.

Both test suites run in hosted static conformance. The full live
conformance run includes L-32, and a dedicated live L-32 verification
step provides explicit evidence.

No published GenX schema or official BrAPI (Breeding Application
Programming Interface) version 2.1 component is changed. This is a
local experimental-reference profile rule rather than a universal
query-parameter standard.

## Release gate

1. Required static conformance including both new test suites.
2. Full live Python reference conformance plus explicit L-32.
3. Existing independent-runtime regression workflow (unchanged
   TypeScript scope).
4. Specification build with no publication drift.
5. Merge only when every workflow passes on the exact reviewed head.
6. Reconfirm both workflows on the resulting `main` merge commit.

Additional Python-only collections remain audit candidates; this
mission does not attest to their duplicate-query handling.

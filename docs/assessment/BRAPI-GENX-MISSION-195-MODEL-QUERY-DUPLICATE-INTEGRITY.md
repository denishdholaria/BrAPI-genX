# Mission 195 — Model Registry query-parameter multiplicity

**Baseline:** `55963cd42a8d7462c2b8ab1ceba0f26815740efd` (Mission 194, pull request #144 merged and post-merge verified).  
**Scope:** Experimental `GET /models` reference and conformance profile only.  
**Finding:** Confirmed cross-runtime duplicate scalar-query ambiguity.

## Audit result

The published model-list operation exposes scalar `modelDbId`, `status`,
`page` and `pageSize` query parameters with a documented HTTP 400 response.
Both reference implementations selected the first of repeated filter values
without detecting ambiguity. Python's generic `_query()` discards all
subsequent values; TypeScript's `URLSearchParams.get()` similarly selects
only the first. For example `/models?status=active&status=revoked` returned
a successful collection based on `active` alone.

| Other collection in Python reference | Audit result | Future scope |
| --- | --- | --- |
| VariableTerm versions | `_query()` selects first | Separate, Python-only |
| Variant matrices | `_query()` selects first | Separate, Python-only |
| FAIR packages | `_query()` selects first | Separate, Python-only |
| Telemetry | `_query()` selects first | Separate, Python-only |
| Seed-lot ledger | `_query()` selects first | Separate, Python-only |

No claim is made that those untested endpoints have been corrected here.

## Bounded reference/conformance correction

- In Python and TypeScript, reject two or more decoded occurrences
  of a recognized Models collection key with HTTP 400, including equal,
  conflicting and empty repeats, and percent-encoded name aliases.
- Check multiplicity *before* collapsing or applying scalar filters.
- Preserve single-key filtering and previous treatment of singly empty
  values (empty Python query values were previously dropped).
- Keep all other endpoint handlers, published GenX contract files and
  official BrAPI (Breeding Application Programming Interface) v2.1
  components unchanged.
- This is explicitly an experimental reference-profile interoperability
  rule; the published specification does not establish a universal
  duplicate-parameter policy.

## Conformance evidence

L-30 is an independently registered, mandatory live probe with
16 exact negative request cases, each expecting HTTP 400.
`Scripts/test_model_query_validation.py` enforces its registration,
exact path/method/expected status list, and fail-closed mutation/live-runner
semantics. `Scripts/test_model_duplicate_query_reference.py` sends the
same 16 invalid requests and six valid single-value controls
to both project-owned runtimes in hosted independent-runtime checks.

The TypeScript model-list implementation already differs from the Python
reference in **positive pagination behavior** (it does not apply `page`
or `pageSize`). That separate, pre-existing limitation remains outside
the duplicate-parameter correction and must not be mistaken for
positive cross-runtime pagination conformance.

## Merge and post-merge gates

1. GitHub-hosted static conformance and L-30 mutation regression.
2. Live Python conformance including L-30.
3. Independent TypeScript conformance L-30, dual-reference negative and
   positive tests, and existing differential regression checks.
4. Specification-generation workflow.
5. Merge only after all pre-merge gates pass on exact reviewed head.
6. Reconfirm both post-merge workflows on the actual `main` merge commit.

No broader route behavior, data model, or normative standard is altered.

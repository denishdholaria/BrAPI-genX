# Mission 202 — Duplicate version queries on individual term and model reads

**Baseline:** `21efd6a6b0ed97b2de481f7049b463d732482387`
(Mission 201 merged). **Scope:** two experimental `GET` item resources.

## Confirmed defect

`GET /variable-terms/{variableDbId}` and `GET /models/{modelDbId}`
advertise a single optional `version` scalar. The Python reference used
`_query()` to select the first decoded nonempty version and ignore repeats.
The TypeScript model item reader similarly used
`URLSearchParams.get("version")`. Both could silently accept conflicting,
equal, blank and encoded-name duplicate selectors instead of rejecting
ambiguous version reads.

## Bounded fix

Python item GET handlers now inspect all decoded `version` occurrences
with `keep_blank_values=True`, returning HTTP (Hypertext Transfer
Protocol) 400 for multiplicity greater than one. The TypeScript model
item handler uses `searchParams.getAll("version")` for the same check.
Single specific version, omitted or singly empty version resolving the
latest **created** record, unknown version 404, path identities, and
unrecognized query keys retain prior behavior.

The shared Python query parser, collection endpoints and published GenX
schemas are untouched. Variable Terms have **no TypeScript reference
handler**, so only model item version behavior receives cross-runtime
verification. This is a development reference profile rule, not a new
universal API standard.

## Executable assurance

- Mandatory **L-37** registers a fresh model and positively reads the
  exact original source record before testing four duplicate selectors.
  It runs against both Python and TypeScript reference servers.
- Mandatory **L-38** similarly publishes a Variable Term, verifies original
  readback, and rejects four duplicate selectors on the Python reference.
- `Scripts/test_versioned_item_query_manifest.py` guards every required
  stateful step and its method, path, capture and assertion against
  weakening, and mutation-tests actual runner rejection.
- `Scripts/test_variable_term_item_query_reference.py` tests two published
  term versions, latest-created fallback, encoded singular version,
  explicit blank, unrelated keys, duplicate rejection and missing-version 404.
- `Scripts/test_model_item_query_reference.py` publishes two complete
  versions with original artifact metadata to both project-owned reference
  runtimes, independently verifying exact version lookup, latest-created
  fallback, singular blank, encoded key, unknown keys, four rejections and
  unknown version 404.

## Release gate

All static conformance, full Python live plus dedicated L-37 and L-38,
independent-runtime differential including TypeScript L-37, and
specification-generation workflow must pass on the exact reviewed head,
then rerun on the merged main commit.

There is no claim of external implementation certification, durability,
authentication enforcement, or semantic version ordering. Official
BrAPI (Breeding Application Programming Interface) version 2.1 components
are unchanged.

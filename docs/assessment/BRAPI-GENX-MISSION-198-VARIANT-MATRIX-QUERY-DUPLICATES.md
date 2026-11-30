# Mission 198 — Duplicate scalar-query integrity for Variant Matrices

**Baseline:** `cf5bdeb250056971f620368684525ef4106957c4`
(Mission 197 merged; no open pull requests).

## Confirmed defect
The experimental Python `GET /variantmatrices` collection advertises four
scalar query keys (`variantSetDbId`, `format`, `page`, `pageSize`).
Its generic `_query()` helper selected the first nonempty decoded value,
silently accepting conflicting, identical, blank and encoded-name duplicates.

## Bounded correction
`_matrix_list()` now parses all decoded query occurrences with
`keep_blank_values=True`, rejects multiple occurrences of recognized
scalar parameters with HTTP 400, and only then selects single nonempty values.
Existing logical-AND filtering, order, pagination, defaults, clamping of
single negative values, single blank values, unknown-key behavior, and
complete stored matrix records are preserved.

The generic helper, adjacent collections and individual matrix reads are
unchanged. The TypeScript reference has no Variant Matrix collection handler;
**cross-runtime parity is not claimed**. This does not modify published GenX
schemas or official BrAPI (Breeding Application Programming Interface) 2.1.

## Evidence
- Mandatory L-33 defines 16 exact negative query paths: conflicting, equal,
  blank and decoded-alias duplicates for each of four scalar keys.
- `Scripts/test_matrix_duplicate_query.py` enforces fail-closed exact
  manifests and mutation-tests every method, path, assertion and runner call.
- `Scripts/test_matrix_query_reference.py` launches a Python-only loopback
  in-memory reference, publishes three original complete matrix records, and
  tests all negatives alongside valid filter conjunction, record retention,
  encoded single keys, empty and unknown keys, page slices and counters.
- Hosted static conformance runs both tests; live conformance includes L-33,
  with a dedicated verification step.

## Release gate
Run static tests, complete Python live conformance, explicit L-33, the
unchanged independent-runtime differential suite and specification-generation
workflow. Merge only when required checks pass on the reviewed head and
recheck both workflows on the resulting main commit.

Out of scope: remaining collections, pagination numeric-precision policy,
external authorization, and independent-service interoperability.

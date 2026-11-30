# Mission 204 — Source-record integrity in filtered, paginated collections

**Baseline:** `a812d26a9153e45667e9839b733aef351575a08a`
(Mission 203 merged). **Scope:** experimental Variant Matrix, FAIR
(Findable, Accessible, Interoperable, Reusable) Package and per-lot
Seed-Lot Ledger readbacks.

## Audit finding

The existing Missions 198–200 Python loopback regressions already compare
complete source records against filtered page slices and validate pagination.
Therefore this mission **does not claim a new runtime bug or duplicate those
handlers**. Its remaining evidence gap is the absence of a dedicated
source-exact, filtered and paginated verification step against the already
running hosted Python reference, and mutation assurance for the page evidence
checker. Existing L-10, L-16 and L-18 cover unfiltered replay, but do not
alone prove that filtered pages preserve original nested source fields.

## New verification

- `Scripts/verify_filtered_collection_source_integrity.py` exercises the
  same self-contained scenario against an isolated loopback server or the
  already hosted live Python reference using `--server`.
- It publishes **13 original source records**: four Variant Matrices,
  four FAIR Packages and five Ledger movements across two lots.
- It performs **26 independent source-exact GET readbacks** including
  combined filters, first page, second page, out-of-range page, source
  ordering, per-lot absolute movement position, unrelated IDs/lots,
  negative filters, and complete nested provenance and identifier fields.
- Unique variant-set keys, distinct test-only license references and
  new lot identifiers isolate the test from unrelated hosted records.
- `verify_exact_page()` requires exact, non-Boolean integer pagination
  metadata, complete source equality (not a selected-field subset), and
  the exact expected page slice from independent original POST bodies.
- `Scripts/test_filtered_collection_source_mutations.py` injects
  provenance, digest, identifier, access-rights, ordering, duplicate-row,
  foreign-lot, position and pagination corruptions. Every altered result
  is required to fail.
- Dedicated static, loopback and hosted live workflow steps make the
  assurance mandatory. Existing registered conformance probes remain
  **60** because this is an additional source-backed verification gate,
  not a new or altered OpenAPI operation.

## Boundaries

These checks are against the **project-owned Python reference** and do
not establish TypeScript parity for unimplemented collections, external
authorization, privacy of a package listing, durable idempotency or
atomicity of cross-lot movements. No published GenX contract, registry,
wire schema or official BrAPI (Breeding Application Programming
Interface) version 2.1 contract is changed.

## Release gate

All new static/loopback/hosted tests, registered conformance, the existing
independent-runtime differential job and specification generation must
pass on the exact reviewed commit. Repeat after merging into `main`.

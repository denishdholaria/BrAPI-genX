# Mission 200 — Seed-Lot Ledger duplicate scalar-query integrity

**Baseline:** `526744ff85730fde84e241b511d6696151687448`
(Mission 199 merged). **Scope:** Python experimental reference collection
`GET /seedlots/{seedLotDbId}/ledger` and its conformance assurances.

## Confirmed defect

The per-lot ledger advertises three query scalar keys: `entryType`, `page`,
`pageSize`. The generic Python `_query()` parser selected the first of
multiple decoded values, silently accepting both conflicting and identical
copies, including empty values and percent-encoded aliases. In a per-lot
movement ledger, ambiguous filter or pagination selection can compromise
the interpretation of an append-only audit trail.

## Correction and compatibility

`_ledger_list()` now retains all decoded occurrences with
`keep_blank_values=True`, rejects repeated recognized scalars with HTTP
(Hypertext Transfer Protocol) 400, and only then selects single nonempty
values. The seed-lot identity is still a path parameter, not a query key.
Existing per-lot isolation, entry ordering and positions, logical filtering,
pagination defaults and clamping, unknown lot behavior, and single-empty
query handling remain unchanged. Unknown query parameters retain their
existing compatibility behavior. The generic query parser and all
other handlers are intentionally untouched.

## Executable verification

- Mandatory live **L-35** registers 12 exact negative paths: conflicting,
  identical, empty and percent-encoded name duplicates for three scalar keys.
- `Scripts/test_ledger_duplicate_query.py` fail-closes missing, weakened
  or bypassed probes, including runner status mutations (200 and 500).
- `Scripts/test_ledger_query_reference.py` starts a loopback-only Python
  reference and publishes three full source-backed records to one lot and
  another record to a different lot. It verifies per-lot source identity,
  ordering, absolute positions, filter behavior, two filtered pages and
  empty/out-of-range results, metadata, and preserved empty/unknown keys.
- Hosted static and dedicated L-35 live conformance steps are mandatory.

No persistent ledger authorization, atomic multi-lot transfer, or external
independent implementation is claimed. The TypeScript reference does not
implement this collection. Published GenX specifications and official BrAPI
(Breeding Application Programming Interface) version 2.1 are unchanged.

## Release gate

All static conformance, full Python live and dedicated L-35 verification,
existing independent-runtime differential and specification generation must
pass on the exact reviewed commit. Recheck on merged `main`. Later missions
cover numeric precision and scientific ledger semantics.

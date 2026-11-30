# Mission 203 — Exact collection pagination bounds in Python-only references

**Baseline:** `4afee3db81bfb2f21d6dd035d6beb377525a4c30` (Mission 202 merged).
**Scope:** five experimental Python reference collections: Variable Terms,
Variant Matrices, FAIR (Findable, Accessible, Interoperable, Reusable) Packages,
Seed-Lot Ledger, and Telemetry. Their TypeScript reference handlers are absent.

## Confirmed defect

The five collection readers parse pagination using unbounded Python `int()`
then return those integers in response metadata and compute
`(page + 1) * pageSize` for slicing. Python can represent arbitrary-size
integers while interoperating JavaScript clients only represent integral
numbers exactly through `2^53 - 1`. A single response could therefore
contain imprecise page coordinates or an overflowed exclusive slice end.
Python `int()` additionally accepts underscored and non-ASCII numerical
strings inconsistent with a plain wire integer grammar.

## Bounded reference-profile fix

One shared `parse_bounded_collection_pagination()` helper, called exclusively
by these five readers, applies an ASCII signed integer syntax check,
parses `page` and `pageSize`, preserves the established defaults
(0 and 1000), clamps valid negative page values to zero and nonpositive
page sizes to one, then rejects coordinates or the *exclusive slice end*
exceeding `9007199254740991` with HTTP (Hypertext Transfer Protocol) 400.

The existing Model Registry and Jobs pagination algorithms, published
schema, official BrAPI (Breeding Application Programming Interface)
version 2.1, duplicate-scalar rejection, data filters and ordering remain
untouched. This is a bounded experimental reference implementation rule,
not an independent interoperability certification.

## Executable verification

- Mandatory **L-39** registers **115 exact requests**: 30 positive safe,
  default, clamped or encoded-name boundaries and 85 invalid, unsafe or
  overflowing negatives across five collection endpoints.
- The Telemetry corpus always includes a nonempty device identifier,
  preventing a missing-device 400 from falsely satisfying invalid-page tests.
- `Scripts/test_python_collection_pagination_manifest.py` fail-closes a
  missing probe, any removed or weakened step, and unexpected runner success
  or rejection on every registered request.
- `Scripts/test_python_collection_pagination_reference.py` publishes
  source-backed full records into an isolated in-memory Python reference for
  all five collections. It asserts original source records, filtered two-page
  slices, exact pagination metadata, near-maximum safe coordinates,
  compatibility defaults and clamping, and 85 malformed/unsafe requests.
- Static and dedicated L-39 live workflow gates are mandatory. Existing
  independent-runtime differential and specification generation remain
  required but do **not** prove these Python-only handlers have TypeScript
  parity.

## Release gate

Require all conformance, local reference, differential and specification
workflows green on the exact reviewed commit. Re-run on merged `main`.
Mission 204 will separately strengthen full source-record identity in
filtered and paginated Matrix, FAIR Package, and Ledger list results.

# Mission 206 — Consolidated query compatibility and cross-runtime precision

**Base:** `7f1bcd746cfcc2600d44b04e089333674ac79edd` (Mission 205 merged).

## Reproducible defect and scope

The Python Model Registry list parsed `page` and `pageSize` directly with
`int()`, accepting underscore-separated numbers (`1_0`) and non-ASCII
numerals (for example Arabic-Indic `١`) as HTTP (Hypertext Transfer
Protocol) 200. The independent TypeScript Model list rejected these forms.
Conversely, Python clamped valid huge *negative* signed integers to 0 or 1,
whereas TypeScript prematurely applied `Number.isSafeInteger()` to the
unclamped value and rejected them. The published specification does not
define a general multi-value query policy; this correction preserves the
existing project-owned experimental reference profile without modifying
the OpenAPI contract.

## Correction

- Python Model list now uses the exact, established
  `parse_bounded_collection_pagination()` parser from Mission 203. It
  enforces ASCII signed-integer syntax, safe positive values and bounded
  exclusive slice ends, and retains singleton blanks, valid negative
  clamping and encoded query names.
- TypeScript Model list parses recognized signed integer text with
  `BigInt`, clamps negatives **before** the JavaScript safe-number check,
  and converts to `Number` only after enforcing the exact bound. It
  therefore mirrors Python for large negative coordinates without
  introducing rounded response metadata.
- Jobs retain their **distinct published unsigned nonempty pagination**
  semantics. All five Python-only experimental collection handlers and
  both item-version read handlers are unchanged.

## Evidence

- Registered **L-40** publishes and captures an original Model before
  performing **7 positive** normalized Model-filtered reads and **12**
  negative malformed, unsafe or overflowing numeric query checks.
  The manifest validator requires every exact step.
- `Scripts/test_model_query_compatibility_manifest.py` guards probe
  registration, all request methods, paths and assertions, and runner
  status mutations.
- `Scripts/test_model_pagination_reference.py` independently verifies
  complete original Model records, pagination metadata, large-negative
  clamps, encoded plus/whitespace, unknown repeated keys and malformed
  numerals against **both** project-owned runtimes.
- `Scripts/test_query_surface_compatibility_reference.py` consolidates
  Python-only compatibility audits across seven collection endpoints and
  both item-version endpoints: decoded duplicates are rejected, unrelated
  repeated keys retain compatibility, Jobs remain strict, and the other
  collections preserve their legacy clamps and safe integer bounds.

## Safety and release gate

No external server certification, durable storage or production security
is claimed. Require static, live, both-runtime L-40, model differential and
specification-generation workflows green on the reviewed commit, then
post-merge `main` verification. Official BrAPI (Breeding Application
Programming Interface) version 2.1 remains unchanged.

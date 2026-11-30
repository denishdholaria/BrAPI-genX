# Mission 192 — Jobs list invalid-query rejection and pagination validation

**Status:** implemented on an isolated branch; hosted verification required before merge.
**Baseline:** `80026702207c5af78dc9d9ff51b47dd2200f0885`.
**Dependency:** Mission 191, Pull Request #141.
**Scope:** `GET /jobs` reference implementations, registered conformance assertions and their mandatory regression workflow.

## Confirmed ambiguity and false-positive

The published GenX Jobs list advertises a six-member lifecycle-status
query enum, integer pagination parameters `page` and `pageSize`,
zero-based page indexing, and an HTTP 400 Bad Request response.
Missions 187–191 validated well-formed list requests but never checked
unsupported enum values or malformed pagination inputs.

Before this mission, both Python and TypeScript reference servers
could respond HTTP 200 with an empty successful list for a non-enum
`status` value; the Python server additionally normalized negative
`page` to 0 and zero/negative `pageSize` to 1. The TypeScript
server already rejected negative values, producing cross-runtime
behavioral disagreement. Explicitly empty values were inconsistently
recognized because Python's default query parser discarded them.

## Bounded correction

- Register a new mandatory live probe **L-29**, independent of L-25
  collection contents and asynchronous Job lifecycle timing.
- Check twelve known-invalid requests: unsupported lifecycle status,
  empty status, invalid status combined with a valid jobType, negative,
  fractional, nonnumeric and empty page values, and zero, negative,
  fractional, nonnumeric and empty pageSize values.
- Require **HTTP 400** rather than an empty successful collection
  or silently clamped pagination for every registered invalid request.
- Align Python and TypeScript reference servers on strict unsigned
  decimal query parsing, zero-based nonnegative pages, positive page
  sizes, and the advertised status enum. Only `GET /jobs` is changed.
- Python preserves explicit empty query values **on this route**.
  Unrelated endpoints and their query handling are unchanged.
- Make L-29 fail-closed in the manifest validator: exact readback
  method, query path, expected status and required probe registration.
- Add a dedicated mutation and synthetic live-runner regression
  suite, executed as a mandatory GitHub Actions static check.
- Preserve valid requests, server-defined default pagination
  behavior, filter combinations and Job confidentiality checks.

## Verification

```sh
python Scripts/test_job_query_validation.py
python Scripts/test_conformance_assertion_manifest.py
python Scripts/test_conformance_workflow_scope.py
python Scripts/checkGenXConformance.py
```

The full GitHub-hosted conformance workflow runs static, live Python
reference, and independent TypeScript runtime checks. The specification
generation workflow must pass on the exact reviewed head before merge.

## Contract and evidence boundaries

The existing Jobs status enum, response choices and query descriptions
justify rejecting unsupported lifecycle-status tokens and malformed
pagination requests. No modification to the official BrAPI
(Breeding Application Programming Interface) version 2.1 shared
pagination components or the published GenX Jobs schema is made.

**Explicit limitation:** the shared `page` and `pageSize` parameter
schemas specify integer types but do not themselves declare numeric
minimums. The reference/conformance profile treats negative page
indices and nonpositive page sizes as invalid based on zero-based
paging semantics and the meaning of a page size; it does **not** assert
that adding JSON Schema `minimum` constraints to official BrAPI
v2.1 would be permissible. This mission does not prescribe an
out-of-range positive page-number behavior, maximum page size,
duplicate query-parameter handling, or generalized query validation
for unrelated resource collections.

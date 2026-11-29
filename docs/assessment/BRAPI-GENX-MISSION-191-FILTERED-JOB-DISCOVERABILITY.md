# Mission 191 — Filtered discovery of an accepted Job

**Status:** implemented on an isolated branch; hosted checks required before merge.
**Baseline:** `13c8ab78e74f84b8a8afec0350830ab28836ce6c`.
**Dependency:** Mission 190, Pull Request #140.
**Scope:** existing L-25 Job-type-only readback, shared filtered-page validator, mandatory collection regression suites, and conformance documentation.

## Confirmed false-positive

L-25 already submits a new `germplasm_search` Job and verifies its
accepted `jobDbId`, `jobType`, and `idempotencyKey` against an
unfiltered `GET /jobs` response. Later it queries
`GET /jobs?jobType=germplasm_search&page=0&pageSize=2` and validates
every filtered response's query shape, Job fields, result confidentiality
and pagination.

Before Mission 191, this **type-only filter** was allowed to return an
empty collection or only unrelated, valid Jobs, even when the newly
accepted `germplasm_search` Job was visible unfiltered. Thus a server
that silently omitted the accepted Job from its own type-filtered
collection could pass all registered probes.

## Bounded correction

- Reuse the **existing mandatory** `filtered_job_type_integrity`
  assertion. Bind its verification to the freshly submitted Job captured
  earlier in L-25, using the server-accepted Job identifier and original
  submitted type and idempotency key.
- Validate the original binding before scanning. Missing or malformed
  original context fails closed; the checker cannot silently degrade to
  the prior structural-only check.
- Traverse every advertised type-filtered page with
  `jobType=germplasm_search` and the same page size. Exactly one Job
  across the reconstructed collection must have the accepted identifier,
  submitted type, and original idempotency key.
- Reject an absent accepted Job, an accepted identifier with a changed
  key or type, a different Job claiming the original key, and duplicate
  identities. Continue rejecting malformed rows, incorrect page
  arithmetic, inaccessible pages, and expired-result disclosure.
- Preserve legitimate lifecycle advancement. The accepted Job may be
  `SUBMITTED`, `RUNNING`, `COMPLETED`, `FAILED`,
  `CANCELLED`, or `EXPIRED`; an expired Job's result must still be
  absent or null.
- Preserve the old empty-list allowance for **other** collection
  assertions that have no independently known matching Job. For this
  type-filtered readback, an empty collection is now a conformance
  failure because a matching Job was just accepted.
- Add positive tests with the accepted Job on the first page or on a
  later advertised page, and negative tests for empty lists,
  unrelated-only rows, changed/missing keys, key collision, and expired
  result disclosure. Update the existing collection-envelope fixtures
  to carry the captured Job rather than fabricated unrelated identities.

## Verification

```sh
python Scripts/test_collection_envelope_integrity.py
python Scripts/test_collection_pagination_arithmetic.py
python Scripts/test_conformance_assertion_manifest.py
python Scripts/checkGenXConformance.py
```

All required GitHub-hosted static/live conformance, independent-runtime
differential, and specification generation checks must succeed before
integration.

## Contract and evidence boundaries

No changes to the published GenX Job wire schema, filtering parameters,
status lifecycle, expiry timing, role/tenant authorization, or official
BrAPI (Breeding Application Programming Interface) version 2.1.
No reference-server implementation changes.

This is a read-after-submit discoverability assertion, justified by
the already verified unfiltered visibility of that same accepted Job.
The Job's status is **not** pinned to its initial submission state;
the type and idempotency key are the immutable binding. Offset
pagination remains non-snapshot-consistent during concurrent mutations;
a moving result set may fail closed rather than yield false evidence.

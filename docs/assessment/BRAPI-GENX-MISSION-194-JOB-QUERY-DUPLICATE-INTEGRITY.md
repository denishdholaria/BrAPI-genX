# Mission 194 — Duplicate Jobs query-parameter integrity

**Baseline:** `c393680826aeaab16e1ac85830bb9bed3fae5013` (Mission 193, pull request #143 merged).
**Scope:** Experimental reference and conformance profile for `GET /jobs` only.
**Audit result:** Confirmed defect; branch-specific correction.

## Reproduction and root cause

Python's `parse_qs(...)[key][0]` and TypeScript's
`URLSearchParams.get(key)` silently select the first recognized query
value. The request `/jobs?status=COMPLETED&status=EXPIRED` could
therefore return a successful list filtered solely by `COMPLETED`.
Identical repeats are also accepted; decoded name aliases are affected.

## Bounded experimental decision

- Return HTTP 400 for multiple occurrences of any one of the scalar
  Jobs query keys: `jobType`, `status`, `page`, and `pageSize`.
  The rule includes equal, conflicting, empty and percent-encoded alias
  duplicates (e.g. `%70age` and `page`).
- Check multiplicity before selecting values, filtering, or paginating.
- Preserve legitimate singular parameters, current optional/default
  behavior and treatment of unknown query keys.
- Leave all other routes, published GenX Jobs schema and official BrAPI
  (Breeding Application Programming Interface) version 2.1 components
  untouched. This is reference/conformance-profile policy, **not** a
  claim that the published API globally mandates rejection of duplicates.

## Evidence and merge gate

Mandatory L-29 includes 15 additional negative
requests asserting HTTP 400. Existing `test_job_query_validation.py`
mutations verify every registered path, method and expected status;
dropping or weakening any is a failure. New
`Scripts/test_job_duplicate_query_reference.py` exercises the same
negative cases and five valid single-value controls against *both*
independent project-owned Python and TypeScript servers; the positive
tests also check expired-result confidentiality. The independent-runtime
GitHub Actions workflow now invokes the new test.

```sh
python Scripts/test_job_query_validation.py
python Scripts/test_conformance_assertion_manifest.py
python Scripts/checkGenXConformance.py
# After starting only the project-owned reference servers:
python Scripts/test_job_duplicate_query_reference.py \
  --a http://127.0.0.1:18080/genx/v1 \
  --b http://127.0.0.1:18082/genx/v1
```

Merge only after hosted static conformance, live Python conformance,
independent TypeScript/differential tests and specification generation
pass for the exact reviewed head. Confirm post-merge workflows on the
resulting main commit. No universal interoperability claim is inferred.

# Mission 196 — Cross-runtime Model Registry pagination integrity

**Baseline:** `5fdc5f2c50b9d85e668de86311a5bacefcdce84d` (Mission 195 merged and post-merge verified).  
**Scope:** Experimental reference/conformance profile for `GET /models` only.  
**Audit finding:** Confirmed disagreement between Python and TypeScript pagination.

## Reproduction

The proposed GenX Model Registry advertises `page` and `pageSize`
and AND-combined model-status/identity filters. Python paginated after
filtering with defaults of page 0 / size 1000 and returned zero total
pages on an empty collection. The TypeScript reference ignored both
pagination parameters, returned all filtered models and always reported
one total page, even for empty collections.

## Bounded experimental decision

- TypeScript now applies zero-based pagination after both filters, in
  registration order; it echoes the requested page and size accurately.
- Match Python's existing default size of 1000 and single-value behavior:
  negative pages clamp to zero, page sizes below one clamp to one and
  an explicitly empty scalar value uses its default. Mission 195
  repeated-query rejection remains in place.
- Check the exclusive slice end against the largest exactly
  representable JavaScript/JSON (JavaScript Object Notation) integer in
  **both** controlled references. Reject overlarge or imprecise
  positive pagination with HTTP (Hypertext Transfer Protocol) 400.
- Empty filter results report `totalCount: 0` and `totalPages: 0`;
  positive out-of-range requests echo `currentPage` but return no rows.
- No published GenX schema or official BrAPI (Breeding Application
  Programming Interface) version 2.1 pagination component is modified.
  This is a reference/conformance interoperability rule, not a
  universal statement about external BrAPI implementations.

## Mandatory evidence

**L-31** registers three distinct versions of a random model identity,
then verifies the complete original source records and all four
pagination metadata fields for: first page, last partial page,
out-of-range page, status-filtered tail, empty status result and
default pagination.

The fail-closed L-31 manifest validator requires exactly the three
publication steps and six readback requests. Dedicated mutation tests
cover changed record identities, reordered pages, duplicate records,
altered artifact digests, missing data, incorrect numeric metadata and
weakening of any required step.

`Scripts/test_model_pagination_reference.py` registers four model
artifacts against each project-owned reference server and exercises
**13 positive and five invalid page-coordinate cases per runtime**.
It tests valid large integers and offset overflows only against
controlled in-memory references, never production services.

## Verification gate

Required: repository-wide static conformance and mutations; live Python
L-31; independent TypeScript L-31; dual-reference finite and numeric
boundary tests; specification generation on the exact reviewed head.
Only after every required check passes may this branch be merged.
Both workflows must then succeed on the resulting merge commit.

Other experimental collection pagination remains outside Mission 196.

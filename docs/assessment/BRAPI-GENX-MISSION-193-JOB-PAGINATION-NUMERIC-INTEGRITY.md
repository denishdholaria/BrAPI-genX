# Mission 193 — Exact Jobs pagination integers across reference runtimes

**Status:** implemented; hosted checks are the integration gate.
**Baseline:** `8fcca32bdbda880c849e7a10f6675e0935107b38`.
**Dependency:** Mission 192, Pull Request #142.
**Scope:** only `GET /jobs` numeric pagination of the project-owned Python and independent TypeScript reference servers, registered invalid-query probe L-29, and independent-runtime regression checks.

## Confirmed cross-runtime gap

Mission 192 introduced strict unsigned-decimal parsing for `page` and `pageSize`. The TypeScript server enforces `Number.isSafeInteger`, but Python still accepts decimal integers beyond the exact JavaScript/JSON number range. Thus `page=9007199254740992` and `pageSize=9007199254740992` previously returned successful (and potentially misleading) Python pagination metadata while TypeScript correctly rejected them.

Separately, checking each numeric input independently does not prevent precision loss when computing the exclusive slice end `(page + 1) * pageSize`. Both servers previously allowed valid-looking parameter pairs whose product cannot be represented precisely by a JavaScript number. Even when a tiny in-memory collection happens to produce an empty slice, the arithmetic is not portable.

## Bounded implementation

- Adopt **9,007,199,254,740,991** (`2^53 - 1`) as the maximum exactly representable Jobs pagination integer for the experimental reference/conformance profile.
- Reject any `page` or `pageSize` above that range and any request whose exclusive slice end exceeds it, returning HTTP (Hypertext Transfer Protocol) 400. Keep `page >= 0` and `pageSize >= 1` from Mission 192.
- On Python, check the range after decimal parsing and before slicing. On TypeScript, use `Number.isSafeInteger` on both original parameters and their exclusive end.
- Extend the **existing mandatory L-29 negative-query probe** with seven new unsafe-number cases: individually oversized values, wider unsigned integers, and pairs that overflow only after slice arithmetic.
- Keep positive boundary requests **out of the public live conformance manifest** to avoid forcing external servers to allocate or process enormous successful page-size requests, and to avoid prescribing the behavior of out-of-range positive page indexes under the shared BrAPI schema.
- Add `Scripts/test_job_numeric_precision_reference.py`, exercised by the independent-runtime workflow against **only the project-owned in-memory Python and TypeScript servers**. It checks four large but exactly representable request pairs, exact integer echoes, returned-count arithmetic, complete slices and expired-result confidentiality, as well as eight invalid/overflow cases.

The L-29 manifest remains fail-closed: all registered invalid requests and their HTTP 400 outcomes are mandatory. The existing `Scripts/test_job_query_validation.py` mutation suite dynamically covers each new entry.

## Verification

```sh
python Scripts/test_job_query_validation.py
python Scripts/test_conformance_assertion_manifest.py
python Scripts/checkGenXConformance.py

# The following is intentionally run only against project-owned test servers:
python Scripts/test_job_numeric_precision_reference.py \
  --a http://127.0.0.1:18080/genx/v1 \
  --b http://127.0.0.1:18082/genx/v1
```

Both hosted conformance (static/live/independent runtime) and schema/specification generation workflows must complete successfully on the exact reviewed commit before merging.

## Scope and limits

This is an interoperability **reference/conformance-profile** rule, not a newly published numeric limit in the underlying specification. No modification to official BrAPI (Breeding Application Programming Interface) version 2.1 shared `page`/`pageSize` components or the GenX Jobs schema is made. Independent implementations supporting exact wider integers are not declared inherently invalid by BrAPI; the bounded experimental reference profile chooses fail-closed rejection for cross-runtime consistency.

No maximum record count, out-of-range positive page behavior, parameter duplication policy, default page size, authentication rule or lifecycle rule is changed. The test server has small finite datasets; the positive near-boundary requests should **not** be executed indiscriminately against production services.

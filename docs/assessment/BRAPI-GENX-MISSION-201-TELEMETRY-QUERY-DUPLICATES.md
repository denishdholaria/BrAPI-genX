# Mission 201 — Telemetry scalar-query multiplicity integrity

**Baseline:** `789bceb116a269eee1e24888d067868f3c7bf046`
(Mission 200 merged). **Scope:** experimental Python reference
`GET /telemetry`, conformance assurance and local reference behavior.

## Confirmed defect

Eight individually scalar query parameters are advertised: `deviceDbId`,
`sensorDbId`, `from`, `to`, `aggregation`, `windowSeconds`, `page` and
`pageSize`. The generic `_query()` helper chose the first nonempty
decoded occurrence. Equal, conflicting, blank and encoded-name duplicates
could therefore silently select the wrong device, sensor, time range,
aggregation window or page.

## Bounded correction

`_telemetry_read()` now parses all decoded query occurrences using
`keep_blank_values=True` and rejects duplicated recognized scalar keys
with HTTP (Hypertext Transfer Protocol) 400 *before* defaulting, validating,
filtering or aggregating. Singly empty values retain their prior unspecified
behavior; the original required device, timestamp, aggregation,
windowSeconds and pagination validation paths are unchanged.
Unknown query keys keep their compatibility behavior. No other
handler or shared parser is modified.

## Executable evidence

- Mandatory **L-36** registers **32 exact duplicate-query negatives**:
  conflicting, equal, explicitly empty and encoded-key cases for each of
  eight scalar names. Every request has a valid nonempty device identity
  (including the repeated-device cases), preventing false positives from
  unrelated required-device validation.
- `Scripts/test_telemetry_duplicate_query.py` enforces exact registration,
  fail-closed manifest mutations, device-baseline integrity, and runner
  failures on unexpected HTTP 200 or 500 at every step.
- `Scripts/test_telemetry_query_reference.py` publishes five complete
  sample records across two devices and two sensors to a loopback-only
  in-memory Python reference. Positive checks protect device/sensor
  isolation, inclusive-start/exclusive-end range semantics, original
  source fields, timestamp ordering, minute means, count buckets,
  empty-window defaults, encoded single values, unknown keys, and raw
  pagination metadata.
- Hosted static assurance, full Python live checks, and a dedicated
  L-36 live run are required.

The project-owned TypeScript reference has no Telemetry list handler;
**cross-runtime parity is not claimed**. The change does not define real
authorization, persistence, timezone-of-record, resampling or new
scientific aggregation rules. Published GenX schema and official BrAPI
(Breeding Application Programming Interface) version 2.1 remain unchanged.

## Release gate

Require passing static, full live, dedicated L-36, existing
independent-runtime differential and specification-generation workflows
on the exact reviewed head, then reconfirm on merged `main`. Future
missions handle numerical precision and broader source-integrity tests.

# Mission 205 — Telemetry time-window and aggregation boundary evidence

**Baseline:** `abea189d7260598539377e53227ca1781aca3ba2`
(Mission 204 merged). **Scope:** experimental Python reference Telemetry
collection, its source identity and its established query/aggregation behavior.

## Coverage audit

Existing Telemetry probes L-21, L-22, L-23, L-26 and L-28 already establish
batch conflict/replay, simple mean, one-sample-per-window means and raw
pagination. Mission 201 added filtered source readbacks and basic count
bucketing. Remaining evidence gaps concern *multiple samples per window*,
samples exactly at start/end boundaries, UTC-equivalent offset filters,
missing time windows, mixed device/sensor source identity and paginated
aggregate results. No new handler bug was established; do not manufacture
a runtime change or claim this defines new scientific policy.

## Added verification

`Scripts/verify_telemetry_boundary_source_integrity.py` publishes eight
full source records to the project-owned Python reference, deliberately
including a different device, a second sensor, points exactly at both time
boundaries, two points in the first minute, and a later gap. It performs
**21 exact source or independently recomputed aggregate reads**, plus
**four invalid query rejections**, across:

- inclusive `from` and exclusive `to`, including a narrow single-point
  window and empty window/gap;
- timestamp equivalence between UTC (Coordinated Universal Time) and
  `+05:30` offsets, with properly percent-encoded plus signs;
- full raw-source values, unit, quality, sensor/device, nested provenance,
  chronological order and exact two-page pagination;
- minute mean/minimum/maximum/count buckets, a two-minute count
  partition, absence of fabricated empty buckets, zero-window default
  behavior and both aggregate page slices;
- exact response metadata and malformed time or negative-window rejection.

`Scripts/test_telemetry_boundary_mutations.py` requires the same
source-exact verifier to reject incorrect timestamps, device/sensor IDs,
quality and provenance, missing/extraneous records, wrong means,
sample counts, bucket identities, order and pagination metadata.
Both scripts run in static or isolated loopback checks, and the verifier
also runs against the existing hosted live reference. They remain
mandatory in the conformance workflow.

## Boundaries

This is a bounded *development reference profile* assessment, not an
independent external time-series implementation or a claim that aggregation
of different sensors, clock drift, quality filtering, sampling frequency,
resampling or missing-value semantics is standardized. Scientific choices
not resolved by the existing specification remain deferred.

No published GenX OpenAPI (Open Application Programming Interface)
contract, official BrAPI (Breeding Application Programming Interface)
version 2.1 contract or registered probe changes. The registered baseline
remains **60**.

## Release gate

Require hosted, loopback, mutation, full static/live, independent-runtime
differential and specification builds all passing on the exact reviewed
commit and again after merge.

# Mission 207 — Query-hardening cycle closeout and evidence boundaries

**Purpose:** reconcile published conformance guidance with the actual
registered controls after Missions 192–206, establish a fail-closed
documentation parity gate, and stop the current query-hardening cycle at an
evidence-backed checkpoint. This is **not** a production-ready or normative
standard declaration.

## Confirmed documentation defect

The Conformance README introduction still said **L-01–L-28** were the
only live registered probes and that **L-29 was not registered**.
By Mission 206 the authoritative registry contains **21 static
(S-01–S-21) plus 40 live (L-01–L-40) = 61** probes. It now uses L-29 for
strict Jobs query validation. An archival L-29 advertisement experiment was
a distinct historical branch concern and is not equivalent to the active
L-29. This mismatch could mislead external readers about current assurance
scope even when all registered tests pass.

## Bounded correction

- Correct the tier table, active registry summary and query-hardening
  probe index in `Specification/BrAPI-GenX/Conformance/README.md`, while
  retaining the historical S-22 nonregistration disclaimer.
- `Scripts/check_conformance_documentation_parity.py` checks contiguous
  registered identifiers, README summary and tier ranges, the active
  L-29–L-40 index, required hosted static/live/independent-runtime
  executions, and mandatory source-backed regressions.
- `Scripts/test_conformance_documentation_parity.py` mutation-tests
  missing registered probes, weakened expectations, stale counts,
  old live ranges, misleading historical claims and removed hosted steps.
- Wire both scripts into mandatory static verification and failure
  diagnostics. No published wire schema or additional registered probe
  is introduced: the baseline remains **61**.

## Evidence ledger: what the current cycle establishes

| Control | Tested evidence | Limitation |
|---|---|---|
| L-29 | Jobs invalid status, unsigned integer and duplicate scalar queries | Only project-owned reference implementations |
| L-30–L-31 | Model collection duplicate keys and source-backed pagination | Not a general consumer compatibility certification |
| L-32–L-36 | Decoded scalar uniqueness across Terms, Matrix, Package, Ledger and Telemetry | Python-only experimental collections |
| L-37–L-38 | Individual resource version queries and stored source retrieval | Variable Term item tests are Python-only |
| L-39 | Exact integer and exclusive slice-end bounds on five Python-only collections | Not a large-storage or resource-exhaustion benchmark |
| L-40 | Shared Python/TypeScript Model query numeric grammar and signed clamping | Only the Model collection subset |
| M204–M205 hosted gates | Full original records, filtered pages and Telemetry temporal/bucket evidence | No external service, secure tenancy, durability or scientific aggregation standardization |

Cross-runtime differential tests use separately authored Python and TypeScript
references **within this project**; only implemented common subsets are
comparable. The Python reference accepts and ignores bearer tokens and uses
in-memory storage. No result is treated as an external conformance certificate.

## Unresolved dependencies and disposition

A snapshot of open repository issues on 2026-11-30 showed **eight
outstanding issues (#16–#23)**, including review of semantic-neighbor
decisions and maintainer authorization, scientific relationship semantics,
the 43 remaining group descriptions (#22), missing-value/phenotyping
decisions (#23), and independent BreedingPipeline service/persistence
verification (#21). These issues remain unresolved unless explicitly
closed with their own required evidence.

**Disposition:** query-parameter reference hardening can pause after
Mission 207, conditioned on all full-repository and merged-main workflow
checks passing. Do not promote GenX or announce production readiness
from these results. Prioritize independent service conformance and
scientific/governance contract decisions before broad deployment claims.

## Required release gates

Run the static parity guard and mutation suite, the complete registered
conformance manifest on the Python reference, the supported cross-runtime
Model/Jobs subset on the TypeScript reference, the independent-runtime
differential checks, and specification generation. All must succeed
on the reviewed branch commit; repeat on merged `main`.

Official BrAPI (Breeding Application Programming Interface) version 2.1
components remain unchanged.

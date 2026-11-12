# Stage 07 — Filtering / validation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `filter_rules.py` | type-aware bond checks, `StructureMatcher` de-duplication |
| `validate.py` | **P4 single validation gate** — PBC-aware min distance (0.5 Å hard fail), occupancy sums, composition drift ≤3 %, charge balance (warn-only for metals), SG sweep, volume/atom, CIF round-trip → `PipelineResult.validation_report`; wired via `orchestrator._validate_final` |
| `geometry.py` | lattice / distance geometry checks |
| `validation.py` | representation-aware validation (VCA = ensemble average, never snapshot-checked) |
| `mesp_check.py` | formal charge / charge-balance plausibility |
| `ordering.py` | **Ewald-sum Monte Carlo** site-ordering surrogate (formal charges; pre-filter only, never a final energy) |
| `site_analysis.py` | post-build site verification |

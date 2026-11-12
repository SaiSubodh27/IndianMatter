# Stage 07 — Filtering / validation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `filter_rules.py` | type-aware bond checks, `StructureMatcher` de-duplication |
| `geometry.py` | lattice / distance geometry checks |
| `validation.py` | representation-aware validation (VCA = ensemble average, never snapshot-checked) |
| `mesp_check.py` | formal charge / charge-balance plausibility |
| `ordering.py` | **Ewald-sum Monte Carlo** site-ordering surrogate (formal charges; pre-filter only, never a final energy) |
| `site_analysis.py` | post-build site verification |

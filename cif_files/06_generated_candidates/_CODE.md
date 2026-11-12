# Stage 06 — Candidate generation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `generate.py` | CrystaLLM loop (needs `CRYSTALLM_CHECKPOINT_PATH`); P11 additive knobs `temperature`/`top_p`/`top_k` (top_p unsupported by the sampler — recorded, not faked) |
| `representation.py` | **technique chooser** — VCA / ordered / SQS / enumerate / ensemble; `build_sqs`, `build_enumerate` (Warren-Cowley SRO scoring) |
| `doping_toolkit.py` | **tested reference implementations** of every doped-path technique: fraction→multiplier, VCA, symmetry-deduplicated enumeration, Ewald MC ordering, SQS glue, Shannon/CFSE/OSPE/JT helpers, relax wrapper (`tests/test_doping_toolkit.py` — 14 passed; SQS skipped: icet absent) |
| `spinel_build.py` | spinel A/B site plan builder; VCA mode (fractional occupancy) vs ordered supercell ranked by **Ewald energy** |
| `doping.py`, `general_doping.py`, `dopant_pipeline.py` | dopant application paths (P6 merge analysis: `11_reports/p6_doping_engine_analysis.md`) |
| `site_preference.py` | **Shannon radii + CFSE/OSPE** octahedral-vs-tetrahedral site decisions (used before building) |
| `supercell.py`, `symmetry_matrix.py`, `symmetry_paths.py` | cell expansion + symmetry ops |
| `parents.py` | parent-structure handling |

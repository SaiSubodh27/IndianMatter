# Stage 06 — Candidate generation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `generate.py` | CrystaLLM loop (needs `CRYSTALLM_CHECKPOINT_PATH`) |
| `representation.py` | **technique chooser** — VCA / ordered / SQS / enumerate / ensemble; `build_sqs`, `build_enumerate` (Warren-Cowley SRO scoring) |
| `spinel_build.py` | spinel A/B site plan builder; VCA mode (fractional occupancy) vs ordered supercell ranked by **Ewald energy** |
| `doping.py`, `general_doping.py`, `dopant_pipeline.py` | dopant application paths |
| `site_preference.py` | **Shannon radii + CFSE/OSPE** octahedral-vs-tetrahedral site decisions (used before building) |
| `supercell.py`, `symmetry_matrix.py`, `symmetry_paths.py` | cell expansion + symmetry ops |
| `parents.py` | parent-structure handling |

# Stage 02 — Classification · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `classify.py` | doped vs undoped; host / dopant / fraction extraction |
| `family.py` | compound family (oxide spinel, perovskite, fluorite…) → bond tolerances |
| `regime.py` | spinel cation distribution decision: normal / inverse / distorted / mixed + inversion λ (D3 regime step) |
| `intent.py` | user intent parsing (technique, site preference, structure type) |
| `fractions.py` | stoichiometry fraction math |

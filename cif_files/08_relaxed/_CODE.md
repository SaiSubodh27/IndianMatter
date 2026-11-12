# Stage 08 — Relaxation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `relax.py` | **MACE** (`mace_mp`, model/device from `.env`) — FIRE/OptimizeBFGS-style minimization, fmax ≤ 0.05 eV/Å, NaN guards, **space group re-derived AFTER relaxation** |
| `mlip.py` | MLIP routing; refuses VCA (fractional occupancy can't be relaxed as force-field snapshot) |

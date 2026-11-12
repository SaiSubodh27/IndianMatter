# Stage 08 — Relaxation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `relax.py` | **MACE** (`mace_mp`, model/device from `.env`) — FIRE/OptimizeBFGS-style minimization, fmax ≤ 0.05 eV/Å, NaN guards, **space group re-derived AFTER relaxation** |
| `symmetry_utils.py` | **P8 SG sweep** — `sg_sweep` (SG at each symprec) + `stable_sg` (longest-run SG, ambiguity flag); doped final SG comes from this |
| `mlip.py` | MLIP routing; refuses VCA (fractional occupancy can't be relaxed as force-field snapshot) |
| `orchestrator.py` | P5 ordering step: disordered doped output → `OrderDisorderedStructureTransformation` (200-atom cap; E914 warn on failure/cap) BEFORE relaxation |

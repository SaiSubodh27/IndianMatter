# MACE — The Full Explanation (what it is, how we relax, what "converged" means)

Folder: `docs\mace\`. Code: `cif_generator\cif_pipeline\relax.py` (wrapper),
`mlip.py` (energy routing). Model: **MACE-MP-0** (Materials Project trained,
auto-downloaded on first use). This document explains everything in plain
language, including the cases where MACE *cannot* act and why.

---

## 1. What MACE actually is

- **MACE** = Message-passing Atomic Cluster Expansion — a *machine-learning
  interatomic potential* (MLIP). It is a **surrogate for DFT**: given atomic
  positions + cell, it predicts **energy and forces** in milliseconds instead of
  hours (DFT costs; MACE-MP-0 was trained on the Materials Project DFT database
  so its energies are on the DFT scale).
- **It is a force field, NOT a symmetry model.** It has no opinion about space
  groups. It only ever does one thing: move atoms (and the cell) downhill in
  energy. Whatever symmetry the structure ends up with is a *byproduct* of
  energy minimization — which is why the pipeline ALWAYS re-derives the space
  group with spglib **after** relaxation and never trusts the pre-relax label.
- **Config in `.env`:** `MACE_MODEL` (small/medium/large or a checkpoint path),
  `MACE_DEVICE` (`cpu` or `cuda`). Calculator is loaded once per process and
  cached (loading takes seconds).

## 2. What "relaxation" means here

A generated (or found) structure sits at *some* point on the energy landscape.
Relaxation = let the atoms and the unit cell slide downhill until nothing feels
a net push. Concretely (`relax.py: relax_with_mace`):

1. pymatgen `Structure` → ASE `Atoms` (`AseAtomsAdaptor`).
2. Wrap the atoms in **`ExpCellFilter`** — this lets BOTH the atomic positions
   AND the cell shape/volume relax together. Essential for generated cells,
   which are often far from equilibrium.
3. Optimize with **FIRE** (a robust molecular-dynamics-style optimizer that
   handles crystals well).
4. Read back: final energy, final max atomic force, and the structure.

## 3. What "convergence" means — the number that decides everything

- **`fmax` (default 0.05 eV/Å):** the relaxation stops when the largest force on
  any atom drops below this. Physically: no atom feels a push bigger than
  0.05 eV/Å — the structure is at (or very near) a local energy minimum.
- **`converged=True`** = the fmax criterion was reached within the step budget.
- **`converged=False`** (E903) = the step budget ran out first. The structure is
  *partially relaxed*: not wrong, just not settled. The pipeline NEVER pretends
  otherwise — the result is returned with `is_reliable=False` and an explicit
  warning: "inspect before use".
- **`max_steps` (default 200):** the hard cap. This is the knob that failed for
  Sr₃Bi₂O₆ on CPU (fmax stuck at 0.25–0.40 after 200 steps → clean E903). Two
  honest fixes: raise `max_steps`, or run on a GPU (Colab T4) where more steps
  are affordable.
- **Typical good result:** NaCl relaxed to fmax 0.0000 eV/Å in 5 steps,
  E = −27.06 eV, SG Fm-3m after relax.

## 4. The NaN/inf guard (E902) — divergence, not slowness

If energy or forces come back **NaN/inf**, the optimizer *diverged* — the
geometry blew up. That is a different failure from "needs more steps":
the sample is REJECTED, counted in the diagnostics, and the generation loop
tries another sample. Convergence failure (E903) can be fixed with more steps;
divergence (E902) means the sample itself is bad.

## 5. Occupancy — the case where MACE is skipped entirely

Force fields need **definite integer atoms** at each position. A disordered /
VCA structure has fractional occupancies ("this site is 50% Mg + 50% Ni") —
there is no single atom to put a force on. `relax.py` detects this
(`not structure.is_ordered` or any multi-species site) and:

- **skips the optimizer entirely** (`relaxation_skipped=True`),
- **preserves the host lattice geometry exactly as-is**,
- still determines and reports the space group,
- stamps the note: "MACE relaxation skipped (ASE requires ordered structures)".

**Why this is correct and not laziness:** averaging forces over a fractional
site is not physics — an MLIP trained on integer configurations has no valid
answer for half-atoms. The pipeline's answer is the P5 ordering step instead:
if you asked for `ordered_output=True` (the default), the orchestrator converts
the disordered average into an **ordered supercell via Ewald enumeration**
(lowest-electrostatic-energy arrangement, 200-atom cap) BEFORE calling MACE —
so the model receives a fully ordered, genuinely relaxable crystal. If ordering
fails or the cap is hit, you get the honest VCA average with an E914 warning
and `representation="VCA"` on the result.

**Downstream of the CIF:** the same rule protects CHGNet property prediction —
`backend/api/calculator_router.py` rejects disordered CIFs with **HTTP 422
E1101** and tells the user to regenerate with `ordered_output=true`. Models get
atoms, not fractions.

## 6. Space group after relaxation

`relax.py: determine_final_space_group` runs spglib (symprec 0.1) on the
relaxed structure. Relaxation can reveal *higher* symmetry than the raw sample
had, or occasionally *break* it via numerical noise — so the pipeline also runs
the **P8 tolerance sweep** (`symmetry_utils.py: sg_sweep/stable_sg`): a space
group is only reported as real if it survives symprec 0.001 → 0.1. If the sweep
disagrees with itself, the result says `symmetry_ambiguous` instead of lying.

## 7. Reading a `RelaxResult` (the contract)

| Field | Meaning |
|---|---|
| `structure` | the relaxed structure (or geometry-preserved disordered one) |
| `energy` | total energy in eV (0.0 when relaxation was skipped) |
| `converged` | fmax criterion met within `max_steps` |
| `max_force` | largest residual force, eV/Å — your "how settled" dial |
| `final_space_group` | spglib result AFTER relaxation (never inherited) |
| `relaxation_skipped` | True for disordered/VCA inputs (geometry preserved) |
| `notes` | the human-readable explanation of what happened |

**Generation-loop logic (generate.py):** a converged-but-bad geometry and an
unconverged-but-promising geometry are told apart; the loop escalates
temperature (`min(T+0.15, 1.5)`) on repeated bad-geometry failures and retries,
up to `max_iterations` (default 5).

## 8. Hardware reality (stated, not hidden)

| Structure | CPU (your PC) | GPU (Colab T4) |
|---|---|---|
| Small cells (NaCl, Fe₂O₃) | converges fast (steps ≤ tens) | trivial |
| Large/complex cells (Sr₃Bi₂O₆, garnets) | can exhaust 200 steps → E903 | converges comfortably |
| CrystaLLM sampling | slow | much faster |

This is exactly why the Colab notebook path exists: same code, GPU runtime.

## 9. Where MACE fits vs the other energy tools

| Tool | Role | Trust level |
|---|---|---|
| Ewald / cluster-expansion MC (`ordering.py`) | cheap electrostatic ordering pre-filter | candidate generator only — NEVER a final energy |
| MACE single-points (`mlip.py`) | re-rank the top few orderings | good ranking signal |
| MACE relaxation (`relax.py`) | local energy minimum + converged forces | the final number used for ranking |
| DFT | ground truth | out of scope for this pipeline (by design) |

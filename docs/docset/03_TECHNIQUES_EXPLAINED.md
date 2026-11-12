# 03 — The Techniques, Explained With Worked Examples

Goal: understand *why* each step exists, so you can debug it yourself.
Numbers below are computed by hand from standard formulas; code is illustrative.

Contents: 1 Shannon radii · 2 CFSE/OSPE · 3 Charge compensation · 4 Spinel inversion · 5 Jahn–Teller · 6 Supercell fractions · 7 VCA vs enumeration vs SQS · 8 Ewald Monte Carlo · 9 CrystaLLM sampling (temperature, top-k) · 10 MACE and FIRE (math) · 11 Convergence, saddles, rattling · 12 Space-group tolerance · 13 Structure matching and match rate · 14 Polymorph example · 15 Validity metrics

---

## 1. Shannon ionic radii — "does the dopant physically fit?"

Ionic radius is **not a constant per element**. It depends on oxidation state, coordination number (CN) and spin. Use **Shannon (1976) effective ionic radii**.

Example (approximate Shannon values, Å; look them up programmatically):

| Ion | CN | Radius (Å) |
|---|---|---|
| Zr⁴⁺ | 6 | ≈ 0.72 |
| Ta⁵⁺ | 6 | ≈ 0.64 |
| Al³⁺ | 6 | ≈ 0.535 |
| Ce⁴⁺ | 8 | ≈ 0.97 |
| Sm³⁺ | 8 | ≈ 1.079 |

Mismatch `Δ = (r_dopant − r_host)/r_host`:
- Ta⁵⁺ on Zr⁴⁺ (CN 6): (0.64 − 0.72)/0.72 ≈ **−11 %** → acceptable.
- Al³⁺ on Zr⁴⁺ (CN 6): (0.535 − 0.72)/0.72 ≈ **−26 %** → poor fit; Al prefers the small Li sites.

Rule of thumb: |Δ| up to ~15 % is favourable; larger needs a big strain penalty. This is a **screening** rule, not a law.

```python
from pymatgen.core.periodic_table import Species
r = Species("Ta", 5).get_shannon_radius("6")
```

---

## 2. CFSE and OSPE — "which coordination does a d-electron ion prefer?"

In a ligand field the d orbitals split. For **octahedral** (Δo): t2g at −0.4Δo, eg at +0.6Δo. For **tetrahedral**: Δt = (4/9)Δo; e at −0.6Δt, t2 at +0.4Δt.

`CFSE_oct = (−0.4·n_t2g + 0.6·n_eg)·Δo`
`CFSE_tet = (−0.6·n_e + 0.4·n_t2)·Δt`
`OSPE = CFSE_oct − CFSE_tet` (octahedral site preference energy; more negative → prefers octahedral)

| Ion (d^n) | Config in oct | CFSE_oct | Config in tet | CFSE_tet (in Δo) | OSPE (Δo) | Prefers |
|---|---|---|---|---|---|---|
| Ni²⁺ d⁸ | t2g⁶ eg² | −1.2 | e⁴ t2⁴ | −0.8·(4/9) = −0.356 | **−0.84** | octahedral (strong) |
| Cr³⁺ d³ | t2g³ | −1.2 | e² t2¹ | −0.356 | **−0.84** | octahedral (strong) |
| Fe³⁺ d⁵ (high spin) | t2g³ eg² | 0 | e² t2³ | 0 | **0** | no preference |
| Mn²⁺ d⁵ (high spin) | same | 0 | same | 0 | **0** | no preference |
| Zn²⁺ d¹⁰ | full | 0 | full | 0 | **0** | no preference |

**Why this matters:** in spinel AB2O4, Ni²⁺ in NiFe2O4 takes the octahedral site (pushing Fe³⁺ into tetrahedral) → **inverse spinel**. Zn²⁺ and Fe³⁺ have zero OSPE, so other factors (size, covalent preference of Zn²⁺ for tetrahedra) decide → ZnFe2O4 is **normal**.

Caveat: OSPE is one term. Electrostatics (Madelung) and size also matter. High-spin vs low-spin changes the numbers.

---

## 3. Charge compensation — "what else must change when the dopant has a different charge?"

Aliovalent doping breaks neutrality. Compensation options: **vacancies**, **interstitials**, **co-dopants**, **changing a host cation's valence** (electronic compensation).

**Example 1 — Ta in LLZO.** Host `Li7La3Zr2O12`. Ta⁵⁺ replaces Zr⁴⁺ → +1 per Ta. Remove 1 Li⁺ per Ta:
`Li7−x La3 Zr2−x Tax O12` → `x = 0.5`: `Li6.5La3Zr1.5Ta0.5O12`.

**Example 2 — Al in LLZO.** Al³⁺ on a Li⁺ site → +2 per Al. Remove 2 further Li⁺ per Al:
`Li7−3x Alx La3Zr2O12` → `x = 0.25`: `Li6.25Al0.25La3Zr2O12`.

**Example 3 — Sm in ceria.** 2 Sm³⁺ replace 2 Ce⁴⁺ → −2 charge. Create 1 O²⁻ vacancy: `Ce1−x Smx O2−x/2`. `x = 0.2`: `Ce0.8Sm0.2O1.9`.

**Order of operations:** site choice fixes which ion is replaced, therefore fixes the charge delta. So exact compensation comes *after* site selection. Do a coarse "is any compensation possible?" screen *before*.

---

## 4. Spinel inversion parameter λ

Spinel AB2O4: tetrahedral (8a) and octahedral (16d) cation sites.

`(A_{1−λ} B_λ)_tet [A_λ B_{2−λ}]_oct O4`

- λ = 0 → **normal** (all A tetrahedral)
- λ = 1 → **inverse** (all A octahedral; half of B tetrahedral)
- λ ≈ 2/3 → **random**

Examples: ZnFe2O4 ≈ normal; NiFe2O4 and Fe3O4 inverse; MgAl2O4 mostly normal but λ grows with temperature.

Why `regime.py` needs it: the doped structure's cation placement changes lattice parameter, properties, and energy. A wrong λ gives a wrong structure even when the formula is right. λ is partly *thermal* (configurational entropy) so it is not always a single ground-state number.

---

## 5. Jahn–Teller distortion

A non-linear molecule/site with a **degenerate electronic ground state** distorts to remove the degeneracy. In an octahedral site this happens when the d-electron count leaves an **unevenly filled eg** (strong) or t2g (weak) set:

- High-spin d⁴ (Mn³⁺): t2g³ eg¹ → strong JT, elongated octahedra
- d⁹ (Cu²⁺): t2g⁶ eg³ → strong JT
- Low-spin d⁷ (Ni³⁺, Co²⁺ LS): eg¹ → JT

Structural result: cubic → lower symmetry. Mn3O4 (hausmannite) is a **tetragonal** spinel; CuFe2O4 can be tetragonal. LiMn2O4 distorts at low temperature.

Pipeline consequence: when a JT ion is present, **relax without forcing the parent's high symmetry**, and expect `c/a ≠ 1`. Your `symprec = 0.1` can hide this distortion (see §12).

---

## 6. Supercell multiplier — "how do I get x = 0.1 with whole atoms?"

You can only replace an integer number *n* of *N* equivalent sites. So `x_real = n/N`.

Spinel primitive cell: 14 atoms, 4 octahedral sites.

| x_target | Need | Sites N | Atoms in supercell | x_real |
|---|---|---|---|---|
| 0.25 | n=1, N=4 | 4 (1 primitive cell) | 14 | 0.25 ✓ |
| 0.125 | n=1, N=8 | 8 (2 cells) | 28 | 0.125 ✓ |
| 0.10 | n=2, N=20 | 20 (5 cells) | 70 | 0.10 ✓ (costly) |
| 0.10 → accept | n=1, N=8 | 8 | 28 | 0.125 (drift 25 %!) |

`resolve_neat_fraction(x_target) → (x_real, multiplier)` is a trade-off: precision vs cell size. **Always report `x_target` and `x_real`.** Your docs also allow a `tol=0.03` composition match (`doped_formulas_match`) — decide whether that means absolute or relative.

---

## 7. VCA vs enumeration vs SQS — three ways to represent a mixed site

**Task:** put 25 % Ta on 4 equivalent Zr-like sites.

| Method | What it is | Cost | Use when |
|---|---|---|---|
| **VCA** (virtual crystal approx.) | one averaged site, occupancy `Zr 0.75 / Ta 0.25` | trivial | XRD-like average structure, quick visualisation. **Not** relaxable by MACE, **not** featurisable by CHGNet |
| **Enumeration** | list every symmetry-distinct way to place *n* dopants in *N* sites, rank by energy | explodes: C(32, 8) = 10,518,300 raw choices for n=8, N=32 | small cells, ordered/low-T ground states |
| **SQS** (special quasirandom structure) | one ordered supercell whose atom–atom correlations best match a *random* alloy | moderate | disordered solid solutions at high T / realistic randomness |

For a binary random alloy at fraction *x*, the pair correlation is (1−2x)² in the ±1 spin picture; SQS searches an ordered cell that reproduces it for the first few neighbour shells.

Decision rule **[REC]**:
- Want the *ground state* → enumerate (or Ewald-MC) then rank by MLIP/DFT.
- Want *realistic disorder* → SQS.
- Want an *XRD average* → VCA.
- Want *ML input* → anything ordered (not VCA).

```python
# SQS with icet (one option)
from icet.tools.structure_generation import generate_sqs
# enumeration with pymatgen needs enumlib installed:
from pymatgen.transformations.advanced_transformations import EnumerateStructureTransformation
```

---

## 8. Ewald Monte Carlo — "cheap ordering energy"

**Ewald summation** computes the electrostatic energy of point charges in an infinite periodic lattice. The raw sum Σ qᵢqⱼ/r converges only conditionally, so it is split:

`E = E_real + E_reciprocal − E_self − E_background`, with `E_real = ½ Σ qᵢqⱼ erfc(α r)/r`.

Check value: NaCl Madelung constant ≈ 1.7476.

**Monte Carlo ordering:** start from a random placement; propose swapping a dopant with a host atom on another site; accept with Metropolis probability `min(1, exp(−ΔE/kT))`; anneal T down. Result: a low-electrostatic-energy ordering.

```python
from pymatgen.transformations.standard_transformations import OrderDisorderedStructureTransformation
t = OrderDisorderedStructureTransformation()
ordered = t.apply_transformation(disordered_structure, return_ranked_list=5)
```

Limits: Ewald sees only point charges — no size strain, no covalency. So **re-rank** the best few with a MACE single-point (`mlip.py` **[DOC]**).

---

## 9. CrystaLLM sampling — temperature and top-k with real numbers

The model outputs a score (logit) for each next token. Probability: `p_i = exp(z_i/T) / Σ exp(z_j/T)`.

Toy logits `z = [2.0, 1.0, 0.1]` for three candidate tokens:

| T | p(token1) | p(token2) | p(token3) | Effect |
|---|---|---|---|---|
| 0.5 | 0.864 | 0.117 | 0.019 | sharp; repeats the likeliest choice |
| 1.0 | 0.659 | 0.242 | 0.099 | model's own distribution |
| 2.0 | 0.502 | 0.304 | 0.194 | flat; diverse but more mistakes |

**Top-k:** keep only the k most likely tokens, renormalise. With k=2, T=1: `[0.659, 0.242] / 0.901 = [0.731, 0.269]`. With k=10 you drop the long tail of unlikely tokens, which in a CIF often means malformed numbers/atoms.

Why mistakes compound: a CIF is hundreds of tokens, so one bad token (wrong coordinate digit) breaks the structure. High T raises per-token error, and errors multiply across the sequence.

CrystaLLM benchmark setting: k=10, T=1.0, 20 attempts per target.

---

## 10. MACE and FIRE — the math behind "relaxation"

### 10.1 What MACE computes

MACE-MP-0 is an **equivariant message-passing neural network potential** trained on DFT data (Materials Project trajectories). It returns total energy as a sum of atomic energies:

`E = Σᵢ Eᵢ`

For atom *i*, neighbour atoms *j* within a cutoff give basis functions made from a radial part and spherical harmonics:

`A_i = Σ_{j∈N(i)} R(r_ij) · Y_lm(r̂_ij) · W · h_j`

MACE then builds **higher-order products** of `A_i` (body-order up to ν+1) so a single layer already captures many-body interactions, and combines them to update node features `h_i`. A readout maps final features to `Eᵢ`.

Because E is differentiable:

`Fᵢ = −∂E/∂rᵢ` (forces) and `σ = (1/V)·∂E/∂ε` (stress, ε = cell strain), both by automatic differentiation.

"Equivariant" means rotating the crystal rotates the forces consistently; E is invariant.

### 10.2 What relaxation means

Find positions **r** and cell **h** that minimise E: ∇E = 0. With a cell filter (`FrechetCellFilter`) the cell degrees of freedom are included, so "forces" include stress terms.

### 10.3 FIRE (Fast Inertial Relaxation Engine)

Damped molecular dynamics with adaptive time step:
1. `P = F·v`.
2. If `P > 0` (moving downhill): mix velocity toward force direction `v ← (1−α)v + α|v|F̂`; after N_min consecutive downhill steps, increase Δt and decrease α.
3. If `P ≤ 0` (overshot): `v = 0`, decrease Δt, reset α.
4. Stop when `max‖Fᵢ‖ < fmax`.

### 10.4 Code

```python
from mace.calculators import mace_mp
from ase.optimize import FIRE
from ase.filters import FrechetCellFilter
from pymatgen.io.ase import AseAtomsAdaptor

atoms = AseAtomsAdaptor.get_atoms(structure)
atoms.calc = mace_mp(model="medium", dispersion=False, default_dtype="float64")
opt = FIRE(FrechetCellFilter(atoms))
ok = opt.run(fmax=0.05, steps=500)      # True/False: converged within 500 steps?
relaxed = AseAtomsAdaptor.get_structure(atoms)
e_per_atom = atoms.get_potential_energy() / len(atoms)
```

Notes:
- `ExpCellFilter` (what your `main.py` shim patches) is **deprecated** in newer ASE; use `FrechetCellFilter` **[VERIFY ASE version]**.
- Universal MLIPs have been reported to **systematically soften** the potential energy surface (under-predicting forces/energies for strained configurations). Don't over-trust small energy differences.
- Always check `NaN/inf` energies and cap `steps`.

---

## 11. Convergence, saddles, and "rattling"

**Technical meaning:** the optimiser stops when `max_i ‖Fᵢ‖ < fmax` (default tolerance in eV/Å).
**Mathematical meaning:** ∇E ≈ 0 → a **stationary point**. The Hessian H = ∇²E decides what kind:
- all eigenvalues ≥ 0 → local minimum (stable);
- some negative → saddle (unstable); phonon imaginary modes.

A symmetric starting structure can sit exactly at a saddle with zero force by symmetry. Remedy: **rattle** (small random displacements) and re-relax:

```python
atoms.rattle(stdev=0.02, seed=42)     # then relax again
```

"Converged" does **not** mean global minimum, DFT-accurate, or the experimental structure.

Typical fmax: 0.05 (screening) → 0.02 → 0.01 eV/Å (phonons, elastic constants).

---

## 12. Space-group detection and `symprec`

`SpacegroupAnalyzer(structure, symprec, angle_tolerance)` calls spglib. It looks for symmetry operations that map the structure to itself **within `symprec` Å**.

Example (conceptual): a Jahn–Teller-distorted spinel has atoms displaced by 0.05 Å from cubic positions.
- `symprec=0.01` → detects tetragonal `I4₁/amd` (correct)
- `symprec=0.1` → detects cubic `Fd-3m` (**wrong**, distortion absorbed)

Therefore report a sweep (`{0.001, 0.01, 0.05, 0.1}`), pick the *tightest* tolerance that is physically justified, and flag mismatches. For *export*, a loose `symprec` is okay for cosmetics but never use it as the physical claim.

---

## 13. Structure matching and "match rate"

`StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5)` decides whether two structures are the same after allowing lattice/rotation/origin differences. Benchmarks (DiffCSP, CrystaLLM papers) use looser `ltol=0.3, stol=0.5, angle_tol=10`.

- **Match rate** = fraction of targets for which at least one generated structure matches.
- **RMSE** = RMS atomic displacement between matched structures, normalised by `(V/N)^(1/3)`.

Warnings: (1) loose tolerances inflate match rate; (2) one match out of 20 attempts is not "20× more accurate"; (3) a NeurIPS 2025 paper ("All that structure matches does not glitter") argues match rate is misleading without accounting for structural variety of the same building blocks.

---

## 14. Polymorph example (what the picker should show)

Formula `TiO2`:

| ID | SG | Prototype | Vol/atom (Å³) | E_hull (eV/atom) | Experimental |
|---|---|---|---|---|---|
| mp-xxxx | P4₂/mnm (136) | rutile | smallest | 0 | yes |
| mp-yyyy | I4₁/amd (141) | anatase | larger | small positive | yes |
| mp-zzzz | Pbca (61) | brookite | between | small positive | yes |

(IDs are placeholders.) The picker lists these with SG, prototype, E_hull, source, and a default highlight; it does not auto-submit.

---

## 15. Validity metrics (copy the literature so numbers are comparable)

| Metric | Definition |
|---|---|
| Structural validity | min pairwise distance > 0.5 Å |
| Compositional validity | passes SMACT charge-neutrality/electronegativity |
| Space-group consistency | declared SG = SG recomputed from coordinates |
| Uniqueness | fraction of generated structures not matching each other |
| Novelty | fraction not matching training/reference set |
| Stability | E_hull below a threshold (papers differ — check definition) |
| SUN | Stable ∧ Unique ∧ Novel |

Always quote the definition when you quote a number.

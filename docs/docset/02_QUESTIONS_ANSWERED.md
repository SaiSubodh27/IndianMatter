# 02 — Your Questions, Answered in Order

Tags: **[DOC]** from your docs · **[VERIFY]** check in code · **[REC]** my recommendation · **[FACT]** general science/engineering fact.
Where I correct a misconception, it is marked **CORRECTION**.

---

## Part A — CIF basics

### A1. What is a CIF file? Does it hold bond lengths and angles?

A **CIF (Crystallographic Information File)** is a text format (IUCr standard) describing a periodic crystal. Core content **[FACT]**:

| Block | Example tags | Meaning |
|---|---|---|
| Identity | `data_NaCl`, `_chemical_formula_sum` | name, formula |
| Cell | `_cell_length_a/b/c`, `_cell_angle_alpha/beta/gamma`, `_cell_volume`, `_cell_formula_units_Z` | lattice, atoms per cell |
| Symmetry | `_symmetry_space_group_name_H-M`, `_space_group_IT_number`, `_symmetry_equiv_pos_as_xyz` / `_space_group_symop_operation_xyz` | space group and its operations |
| Atoms | `loop_ _atom_site_label _atom_site_type_symbol _atom_site_fract_x/y/z _atom_site_occupancy _atom_site_Wyckoff_symbol _atom_site_symmetry_multiplicity` | *symmetry-unique* atoms, fractional coordinates, occupancy |
| Thermal | `_atom_site_U_iso_or_equiv`, `_atom_site_aniso_*` | displacement parameters (experimental) |
| Oxidation | `_atom_type_oxidation_number` | optional |
| Experiment | `_diffrn_radiation_wavelength`, `_refine_ls_R_factor_gt`, `_cell_measurement_temperature` | experimental CIFs only |
| Provenance | `_journal_*`, `_database_code_ICSD`, `_cod_database_code` | source |
| Geometry (optional) | `_geom_bond_atom_site_label_1/2`, `_geom_bond_distance`, `_geom_angle_*` | bond lengths/angles |

**CORRECTION:** bond lengths and angles are **not** the primary data. A CIF's real content is *cell + space group + atom positions*. Bond lengths and angles are **derived** from those. They appear as explicit loops only in some refined experimental CIFs. Pymatgen- and DFT-exported CIFs normally omit them. In your pipeline, `filter_rules.py` computes distances itself from the coordinates.

Minimal example (rock salt):

```
data_NaCl
_cell_length_a 5.64
_cell_length_b 5.64
_cell_length_c 5.64
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_symmetry_space_group_name_H-M 'F m -3 m'
_symmetry_Int_Tables_number 225
loop_
 _atom_site_label
 _atom_site_type_symbol
 _atom_site_fract_x
 _atom_site_fract_y
 _atom_site_fract_z
 _atom_site_occupancy
 Na1 Na 0 0 0 1
 Cl1 Cl 0.5 0.5 0.5 1
```

Only 2 atom rows are written. The space-group operations expand them to the 8 atoms of the conventional cell.

### A2. DFT CIF vs pymatgen CIF vs XRD CIF — and the common normalised form

**CORRECTION:** these are not three formats. There is one format (CIF). They differ in **provenance**.

| | Experimental / XRD CIF | DFT CIF (MP, OQMD, JARVIS…) | "Pymatgen CIF" |
|---|---|---|---|
| What it is | refined structure from diffraction (Rietveld/single-crystal) | geometry optimised at 0 K by DFT | **not a source** — pymatgen is a *reader/writer*. Any CIF you write with it |
| Lattice | measured at a temperature; uncertainties like `5.6402(3)` | PBE-type lattices are typically a few % off experiment (PBE tends to overestimate) | whatever structure you gave it |
| Atoms | may have **partial occupancies/disorder**; often **H missing** | fully ordered | as given |
| Extras | thermal parameters, R-factors, wavelength | none | none, symmetry depends on `symprec` |
| Symmetry | from refinement | detected by tolerance | detected by `symprec`; if no `symprec`, often written as P1 |

**Common normalised form [REC]:** a pymatgen `Structure` that is
1. **ordered** (no partial occupancy),
2. **symmetry-standardised** (`SpacegroupAnalyzer.get_primitive_standard_structure()` for ML input; `get_conventional_standard_structure()` for human-readable CIF),
3. **lattice-reduced** (Niggli: `structure.get_reduced_structure()`),
4. **stripped** of uncertainties/ADPs and sorted,
5. tagged with *provenance* (experimental / DFT / generated) and the `symprec` used.

```python
from pymatgen.core import Structure
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

s = Structure.from_file("input.cif")
assert s.is_ordered, "order first (enumeration / SQS)"
sga = SpacegroupAnalyzer(s, symprec=0.01)
prim = sga.get_primitive_standard_structure().get_reduced_structure()
```

---

## Part B — Your intended flow

### B0. "Compound is sent by POST via FastAPI; fast recognition and classification happen first." 

Correct per **[DOC]**: `POST /cif/api/generate` → `run_pipeline`. The fast, no-generation path is `POST /cif/api/parse-formula` (recognition + composition breakdown + doping classification + site recommendations). Use `parse-formula` as a pre-flight call from the UI so users learn about E10x/E20x errors before a slow generation starts.

---

## Part C — Stage 0 (`recognition.py`)

### C1. What does Stage 0 check: text? charge balance? pseudo elements?

**[DOC]** sub-steps: `clean_formula_text` → `reject_pseudo_elements` → `extract_formula_candidates` → `resolve_x_notation` → `lookup_abbreviation` → `lookup_common_name` → `_try_case_normalization`.

- **Text noise:** "Lithium iron phosphate (LiFePO4) cathode, 99%" → candidate `LiFePO4`.
- **Pseudo elements:** placeholder or fictitious symbols (e.g. `R`, `M`, `X`, `Ln`, `Dummy`) cannot be built into a structure → reject.
- **Charge balance:** **not a Stage 0 check per your docs.** Charge checks live in doping (`_check_charge_compensation`) and `filter_rules.py`. **[REC]** add an *advisory* check here with `Composition.oxi_state_guesses()`. Treat empty result as a **warning**, not a rejection (intermetallics, sulfides with S–S bonds, mixed-valence compounds like Fe3O4 can fail naive guesses).

### C2. How are acronyms, mineral names and case fixes handled?

- **Acronyms** (`LLZO`, `LATP`, `NMC811`, `LCO`): dictionary lookup `lookup_abbreviation`. `NMC811` is not a formula — it encodes a ratio: `LiNi0.8Mn0.1Co0.1O2`. A dictionary must store *pattern rules*, not just strings.
- **Mineral names** (`spinel`, `perovskite`, `rutile`): `lookup_common_name`. Caution: a mineral name names a **structure type or phase**, often not a single formula (spinel = MgAl2O4 *and* a whole family). Return the formula **plus** a structure-type hint.
- **Case normalisation:** `lifepo4` → `LiFePO4`. Dangerous when ambiguous: `co` → `Co` or `CO`; `ni` vs `NI`; `cu` vs `CU`. Rule: try normalisation, then **validate** every candidate against real element symbols and ask the user if more than one valid parse exists.

### C3. Can we call an LLM API without disturbing the workflow?

Yes, if it is **a fallback only, behind a validator**. **[REC]** design:

1. Deterministic steps run first. LLM runs only if they fail (or on explicit flag).
2. LLM must return **strict JSON** `{"formula": "...", "confidence": 0-1, "reason": "..."}`.
3. **Never trust the string.** Run it through `pymatgen.Composition`. Reject if it does not parse or contains non-elements.
4. Mark the result `source="llm_suggested"` and **show it to the user for confirmation** (same pattern as the polymorph picker). LLMs hallucinate formulas.
5. Cache by hash of the input; set timeout (e.g. 5 s) and fall back to `failed` (E203).
6. Feature-flag it: `LLM_RECOGNITION=on|off`.

```python
# cif_pipeline/recognition_llm.py
import json, os, hashlib
from pymatgen.core import Composition

_SYSTEM = ("You convert material names/acronyms to a single chemical formula. "
           "Reply ONLY with JSON: {\"formula\": str, \"confidence\": float, \"reason\": str}. "
           "If unsure, set formula to null.")

def llm_resolve(text: str, client, cache: dict) -> dict | None:
    if os.getenv("LLM_RECOGNITION", "off") != "on":
        return None
    key = hashlib.sha256(text.encode()).hexdigest()
    if key in cache:
        return cache[key]
    resp = client.messages.create(model=os.getenv("LLM_MODEL"), max_tokens=200,
                                  system=_SYSTEM,
                                  messages=[{"role": "user", "content": text}],
                                  timeout=5)
    try:
        data = json.loads(resp.content[0].text)
        if not data.get("formula"):
            return None
        Composition(data["formula"])          # raises if invalid
        data["needs_confirmation"] = True
        cache[key] = data
        return data
    except Exception:
        return None
```

Hook point: end of `recognize_compound_formula`, after `_try_case_normalization` fails.

---

## Part D — Stage 1 (`classify.py`, `site_preference.py`)

### D1. How is doped vs undoped decided? "If we get decimal values we assume doped" — is that right?

**[DOC]** hierarchy: (1) request hint, (2) NLP phrasing ("doped with", "substituted by"), (3) fractional stoichiometry, (4) site-substitution analysis (iso/aliovalent), (5) disambiguation, (6) spinel sublattice.

**CORRECTION / risk:** "decimals ⇒ doped" is only a heuristic. Counter-examples:

| Formula | Decimals? | Actually |
|---|---|---|
| `Li0.5CoO2` | yes | **delithiated**, vacancies, not a dopant |
| `Fe0.95O` | yes | **non-stoichiometric** (wüstite) |
| `Ba0.5Sr0.5TiO3` | yes | **solid solution** (A-site alloy); acceptable to treat as "doping spec" but both ends are major components |
| `Li1+xAlxTi2-x(PO4)3` | symbols | needs `x` first |
| `LiNi0.8Mn0.1Co0.1O2` | yes | **multi-cation** site mixing, not a classic dopant |
| `Li7La3Zr2O12` + "Ta" in text | no decimals | doped via text |

Better test **[REC]**: (a) find the *parent* (closest ordered stoichiometric known compound), (b) compute what changed relative to the parent: which sites, which species, charge delta. Report **confidence** and the rule that fired.

### D2. How does `site_preference.py` decide? Is it Shannon radius, CFSE and atomic radius?

**CORRECTION:** use **Shannon *ionic* radii** (depend on oxidation state, coordination number, spin state) — not atomic radii. Pymatgen provides them:

```python
from pymatgen.core.periodic_table import Species
Species("Fe", 3).get_shannon_radius("6", spin="High Spin")   # Fe3+, octahedral
```

**[DOC]** uses `CrystalNN` (coordination), `recommend_site_for_dopant()` (Shannon radii + CFSE). A proper ranking combines:

| Factor | Why |
|---|---|
| Ionic-radius mismatch (e.g. |Δr|/r ≲ 15% favourable) | strain energy |
| Oxidation-state match / charge delta | aliovalent doping needs compensation |
| Coordination number & geometry | site must accept the dopant's preferred CN |
| **CFSE / OSPE** | d-electron ions prefer octahedral or tetrahedral sites |
| Electronegativity/bonding | covalency |
| Bond-valence sum of the site after substitution | local over/under-bonding |
| Ewald/MLIP energy (best, expensive) | direct energy ranking |

See `03_TECHNIQUES_EXPLAINED.md` §CFSE for worked numbers.

---

## Part E — Stage 2 (`matching.py` normalisation)

### E1. Does normalisation reduce to a balanced unit cell, or produce a proper doped compound?

**CORRECTION:** neither. Normalisation (`normalize_formula_with_trace`) is **string/composition canonicalisation**: reduce by GCD, order elements consistently, resolve `x`, produce a **trace** of rewrites. It does **not** build a unit cell (the cell's formula-unit count Z comes from a structure) and does **not** balance charge.

Examples:

| Input | Canonical |
|---|---|
| `Na2Cl2` | `NaCl` |
| `O12Zr2La3Li7` | `Li7La3Zr2O12` (reordering only; the composition must never change) |
| `Li6.5La3Zr1.5Ta0.5O12` | cannot reduce to integers; stays fractional → handled by `fractions.py` with a supercell later |

So for doped compounds the "proper unit cell" is decided later (`fractions.py`: `x_target → (x_real, supercell multiplier)`).

---

## Part F — Stage 3 (`search_external.py`) and the internal DB

### F1. How are MP, OQMD, JARVIS and COD queried in parallel?

**[DOC]** concurrent queries. It is I/O-bound → threads or `asyncio` are right.

```python
from concurrent.futures import ThreadPoolExecutor, as_completed
def search_all(formula):
    jobs = {"mp": q_mp, "oqmd": q_oqmd, "jarvis": q_jarvis, "cod": q_cod}
    out, errors = {}, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fn, formula): name for name, fn in jobs.items()}
        for f in as_completed(futs, timeout=15):
            name = futs[f]
            try: out[name] = f.result()
            except Exception as e: errors[name] = repr(e)   # one DB failing must not kill the rest
    return out, errors
```

### F2. How are duplicates avoided? How many pairs?

The same experimental structure usually appears in all four (MP, OQMD, JARVIS derive many entries from ICSD; COD holds the open version). **[FACT, general]**

Method **[REC]**, cheap → expensive:
1. **Group key:** `(reduced_formula, space_group_number, round(volume_per_atom, 1), nsites)`.
2. Inside a group, confirm with `StructureMatcher` (expensive).
3. Prefer cross-database IDs (ICSD/COD ids in metadata) when present.

Pair count: with *m* candidates, brute force is m(m−1)/2 matcher calls; for 4 databases with 1 hit each that is 6. With the group key you only run the matcher inside groups, usually a handful. Cheap keys first.

### F3. How long does it take? Local mirror vs API; GPU/cloud?

**[ESTIMATES — measure with the latency script in `04_*`]**

| Route | Typical latency (order of magnitude) |
|---|---|
| Remote API per DB | 0.3–5 s each; parallel total ≈ slowest, ~2–10 s, plus failures/timeouts |
| Local indexed mirror (SQLite/Parquet keyed by reduced formula) | ~1–50 ms |

So a local mirror is **~100–1000× faster** per lookup and removes rate limits and outages. Cost: disk, a periodic refresh job, license checks (ICSD is not open).

**GPU/cloud:** **irrelevant for database lookup** (I/O-bound). GPU helps CrystaLLM sampling and MACE relaxation. Cloud helps with bandwidth/uptime, not with GPU for lookups.

### F4. How are polymorphs handled? What distinguishes them?

**Polymorphs** = same composition, different structure. Examples: TiO2 (rutile, anatase, brookite), SiO2 (quartz, cristobalite…), ZnS (zincblende, wurtzite), C (diamond, graphite), Li7La3Zr2O12 (cubic vs tetragonal).

Distinguishing features **[REC]**: space-group number, structure prototype (AFLOW label: anonymous formula + SG + Wyckoff sequence), volume/atom, coordination numbers, energy above hull, experimental vs theoretical flag.

```python
from pymatgen.analysis.prototypes import AflowPrototypeMatcher
AflowPrototypeMatcher().get_prototypes(structure)
```

### F5. What does `ambiguous_polymorphs` — "UI picker, never auto-picked" — mean? Do we give the most stable one? Do databases really contain polymorphs?

Meaning: more than one **distinct** structure was found for that formula and the system **refuses to guess**. It returns the candidate list; the user picks via `POST /cif/api/resolve-disambiguation`.

Why not auto-pick the most stable:
- The most stable at 0 K is not what the user wants (anatase TiO2 is metastable but widely used; high-T phases; battery phases such as metastable layered forms).
- DFT E_hull has ±tens of meV error, so close polymorphs can be mis-ranked.
- Silent guesses make wrong data look authoritative.

Yes, databases contain many polymorphs (and many *theoretical* hypothetical ones with high E_hull).

**[REC]** Show a **pre-selected default** (experimental first, then lowest E_hull) and require confirmation. For batch mode add an explicit `policy` (e.g. `lowest_ehull`) recorded in the output.

### F6. The internal database ("database.py for recently stored CIFs"): which DB, how is cache handled?

Your docs list `search_internal.py` / `_query_internal_db()`; they do **not** say what store it uses **[VERIFY]**. **[REC]**:

| Layer | Choice |
|---|---|
| L1 in-process | `cachetools.TTLCache` / `functools.lru_cache` |
| L2 persistent | MongoDB collection `cif_cache` (you already run Mongo) or SQLite for single-node |
| Key | `sha256(canonical_formula + doping_spec_json + request_options + pipeline_version + crystallm_ckpt_hash + mace_version + seed_policy)` |
| Value | `cif_string`, `space_group`, `energy_per_atom`, `source`, `tier`, `trace`, `created_at` |
| Rules | do **not** cache `failed`; cache `is_reliable=False` only with the flag; invalidate by version; **generation is stochastic** → key must include the seed or store all candidates |

Also: look here **before** the 4 external APIs.

---

## Part G — Doped path A (`doping.py`, `site_preference.py`)

### G1. Identify the base compound and family; fetch from external DB; generate via CrystaLLM only if absent. Is CrystaLLM "only good at producing CIF and predicting the space group"?

Your flow is right: `resolve_parent_structure()` → DB first, CrystaLLM fallback **[DOC]**.

Example: `Li6.5La3Zr1.5Ta0.5O12` → parent `Li7La3Zr2O12` (garnet LLZO), dopant Ta⁵⁺ on the Zr site (16a), fraction 0.25 of Zr sites, charge compensated by Li vacancies.

**CORRECTION:** CrystaLLM *emits a whole CIF as text*, including a space-group line and coordinates. Its space group is **not trustworthy**: your own docs say to always recompute after relaxation. Its measured match rate on benchmarks is far from reliable (see `04_*`). So for doped oxides **a DB parent is much better**.

### G2. What does `site_preference.py` do (Shannon table, CFSE)? 

See D2 and `03_*`. Output: ranked candidate sites with scores. The code part (Shannon table) comes from pymatgen's data (`Species.get_shannon_radius`), CFSE from a d-electron lookup (`d^n`, field strength, geometry).

### G3. Why charge compensation *after* site preference? Why not before?

Because the charge to compensate depends on **which site** is replaced:

```
Charge delta = ox(dopant) − ox(replaced ion on chosen site)
Ta5+ replacing Zr4+  →  +1 per Ta  →  remove 1 Li+ (Li vacancy) per Ta
Al3+ replacing Li+   →  +2 per Al  →  remove 2 further Li+ per Al (3 Li lost per Al:
                        Li7 → Li6.25 for 0.25 Al, i.e. Li6.25Al0.25La3Zr2O12)
```

Different site, different delta. So the *exact* compensation must be after the site choice.

**[REC] improvement:** do a **coarse** charge-feasibility screen *before* ranking (discard sites with impossible deltas), then exact compensation after.

Second example (fluorite): Sm³⁺ in CeO2 (Ce⁴⁺ site): 2 Sm³⁺ replace 2 Ce⁴⁺ → −2 charge → create 1 O²⁻ vacancy. Formula `Ce1−xSmxO2−x/2`, e.g. `Ce0.8Sm0.2O1.9`.

### G4. What is disordered occupancy? How does MACE handle it? Relax or not?

**Disordered occupancy:** a crystallographic site is shared by more than one species, or occupied with probability < 1, e.g. `Zr 0.75 / Ta 0.25` on one site, or `Li 0.5`.

**MACE cannot relax it** — it needs concrete atoms with integer species at each position (ASE `Atoms` has no partial occupancy). **[DOC]** says the pipeline *deliberately skips MACE* for fractional-occupancy (VCA) structures and preserves them as is. Consequences:
- No relaxation → lattice stays at the parent's value.
- **Downstream CHGNet featurisation also needs ordered atoms** → `/app/predict` would fail or be wrong.

**[REC]** Offer two outputs: (1) VCA/average CIF (good for XRD simulation), (2) ordered supercell (SQS or ground-state ordering) relaxed with MACE (good for ML/DFT-like use).

### G5. What do `filter_rules.py` and "fractional occupancy" mean here? How is it handled?

`validate_doped_structure()` **[DOC]** checks interatomic distances and charges. Fractional occupancy = site occupancy `o ∈ (0, 1]`. **Rules to enforce [REC]:**
- per-site Σ occupancy ≤ 1 (<1 means vacancy; >1 is invalid);
- total composition equals target within tolerance (docs: `doped_formulas_match(tol=0.03)`);
- for ordered supercells, atom counts integer and `x_real` close to `x_target`;
- no partial-occupancy sites passed forward to ML.

---

## Part H — Undoped path (`generate.py`)

### H1. How is the prompt built; where does it live?

In `generate.py`, `build_prompt(formula, space_group)` **[DOC]**. CrystaLLM is prompted with a CIF *header*: the `data_` block carrying the **cell composition** (formula × Z) and optionally the space group. The CrystaLLM benchmark text states that models are "prompted with only the cell compositions" **[source: CrystaLLM paper]**. Exact string format: see `bin/make_prompts.py` in the CrystaLLM repo **[VERIFY]**.

Hidden issue: you must choose **Z** (formula units per cell). Strategy **[REC]**: try Z ∈ {1, 2, 4, 8} (or as chemistry suggests), sample each, relax, rank.

### H2. How do we know the space group, and what if there are several combinations?

You usually don't. Options: (a) user gives it, (b) leave it out and let the model choose, (c) enumerate plausible SGs and condition on each. Then: **sample many → filter → relax all → rank by MACE energy per atom → keep candidates within an energy window** (e.g. ≤ 20–30 meV/atom of the lowest). If more than one *distinct* SG survives, return `ambiguous_polymorphs` **[DOC: top 5]**.

### H3. How do `temperature` and `top_k=10` affect generation? How do we change them (and MACE)?

At each token the model produces probabilities. 
- `top_k = 10`: only the 10 most likely next tokens may be sampled.
- `temperature T`: probabilities ∝ exp(logit / T). Low T → sharp, repetitive, high validity, low diversity. High T → flatter, diverse, more invalid.
- The CrystaLLM benchmark used k = 10, T = 1.0, 20 attempts.

Your loop raises T by 0.15 up to 1.5 when bond failures dominate **[DOC]**. **[REC]** treat sceptically (see `01_*` §5.2): vary Z and SG first.

These knobs do **not** exist in MACE. MACE/ASE knobs are: `fmax`, `steps`, optimiser, cell filter, dtype, device.

### H4. What is `fmax`? How is `fmax = 0.05` controlled?

`fmax` is the **force convergence threshold** in eV/Å: the relaxation stops when the largest atomic force magnitude (including cell-stress terms when a cell filter is used) falls below it. It is a parameter of `relax_with_mace(...)`, then `optimizer.run(fmax=0.05, steps=N)`. 

- 0.05 eV/Å: coarse, fine for screening.
- 0.01–0.02 eV/Å: tighter, needed for phonons/elastic constants.
Tighter → more steps/time. Always also cap `steps`.

### H5. Explain the MACE code and math; what does "converging" mean?

See `03_*` §MACE for the full derivation. Short form:

```python
from mace.calculators import mace_mp
from ase.optimize import FIRE
from ase.filters import FrechetCellFilter       # replaces deprecated ExpCellFilter

calc = mace_mp(model="medium", dispersion=False, default_dtype="float64", device="cuda")
atoms = AseAtomsAdaptor.get_atoms(structure)
atoms.calc = calc
opt = FIRE(FrechetCellFilter(atoms), logfile="relax.log")
converged = opt.run(fmax=0.05, steps=500)       # returns True if converged
```

**Convergence (technical):** the optimiser stops because `max_i ‖F_i‖ < fmax`. 
**Mathematical:** it has reached an approximate **stationary point** of E(positions, cell): ∇E ≈ 0. That is a **local minimum or a saddle point**; the gradient alone doesn't tell you which (check phonons/Hessian for that), and it need not be the *global* minimum.

### H6. What does `SpacegroupAnalyzer` do? How do we "take care" of it?

It uses spglib to find the symmetry operations of the structure **within a tolerance** (`symprec` Å, `angle_tolerance` °) and returns the space group, standardised cell, etc. Your export uses `symprec=0.1`, which is loose; pymatgen's default is 0.01.

Care **[REC]**: compute at several tolerances; if the SG changes between 0.01 and 0.1, flag it:

```python
def sg_sweep(s):
    return {tol: SpacegroupAnalyzer(s, symprec=tol).get_space_group_symbol()
            for tol in (0.001, 0.01, 0.05, 0.1)}
```

### H7. What does "recomputing" the space group mean? 

After relaxation the atoms have moved. Also a generated header may be inconsistent with its own coordinates (CrystaLLM's own validity test checks space-group consistency). So you discard the header and analyse the final coordinates.

### H8. How many CrystaLLM iterations? What is the loop condition?

Your docs say "until `max_iterations` reached" and never give the number **[VERIFY constant in `generate.py`]**. Loop ends when a candidate passes filter + relax-convergence (and the SG question is settled), or the iteration cap hits → `is_reliable=False`.

### H9. Aren't matminer/pymatgen used for these checks? How are they handled in code?

Pymatgen/matminer/smact already provide standard checks: `Structure.is_valid()`, `Composition.oxi_state_guesses()`, `BVAnalyzer`, `CrystalNN`, `SpacegroupAnalyzer`, `smact_validity`. Your `filter_rules.py` uses custom rules (bond lengths, coordination polyhedra, charge balance) **[DOC]**. **[REC]** wrap the standard ones so your numbers are comparable to papers.

---

## Part I — Doped path B and why there are two blocks

### I1. Why two doped paths instead of one?

**[DOC]** is silent on the reason. **[REC]** assessment: path A (`doping.py`) is generic substitution; path B (`dopant_pipeline.py`) is structure-aware (family, regime, representation, ordering). That looks like later work layered on earlier work. Two engines mean two behaviours for the same input. **Merge:** keep `doping.py`'s `resolve_parent_structure`, hand the rest to `dopant_pipeline`.

| | Path A `doping.py` | Path B `dopant_pipeline.py` |
|---|---|---|
| Called by | orchestrator (`/generate` for doped) | `/cif/api/doped-cif` |
| Parent | `resolve_parent_structure` | `family.classify_family` |
| Site choice | `site_preference` | `regime` + family rules |
| Fractions | direct | `fractions.resolve_neat_fraction` |
| Disorder | VCA → skip MACE | VCA / ordered / SQS / enumeration |
| Ordering | none | Ewald Monte Carlo + MACE |
| Special | — | `spinel_build`, `general_doping` |

### I2. What do inversion λ and Jahn–Teller mean after `family.py`?

Once the structure family is known (say spinel), you must know *how the cations are arranged* and *how the lattice distorts*. See `03_*` §Inversion/Jahn–Teller with the formulas and examples (NiFe2O4 inverse, ZnFe2O4 normal, Mn3O4 tetragonal).

### I3. Supercell multiplier, VCA, SQS, enumeration, Ewald Monte Carlo, round-trip stoichiometry, optional CIF check

All explained with examples in `03_*`. Short answers:
- **Supercell multiplier:** repeat the cell so that x = n/N with integer n.
- **VCA:** one averaged site (fractional occupancy). Cheap, unrelaxable, XRD-like.
- **Enumeration:** list all symmetry-distinct orderings in a supercell (exact, combinatorial).
- **SQS:** one ordered supercell whose atom-correlations mimic a random alloy.
- **Ewald Monte Carlo:** swap atoms, accept/reject by electrostatic (Ewald) energy to find low-energy orderings.
- **Round-trip stoichiometry:** compute composition of the built structure and compare to the target.
- **Optional CIF check:** write → re-read → compare composition, SG, lattice.

### I4. Are we generating a DFT-like CIF or an XRD-like CIF?

**DFT-like** (ordered, 0 K, MLIP-relaxed), **not** XRD-like. Evidence: MACE-MP-0 is trained on DFT (PBE-level) data and relaxes to a 0 K ordered ground state. An XRD-like CIF is an average structure at finite T with thermal parameters and partial occupancies. VCA outputs resemble the XRD-average more than relaxed ordered ones. Label outputs accordingly (`level = "MLIP-relaxed, DFT-like"`).

### I5. What does `general_doping.py` do; what is the A/B/"two blocks" difference?

**[DOC]** `general_doping.py`: 11-stage universal engine for **non-spinel** families (Wyckoff orbits, electrostatic ranking, neutral vacancies). In path B the family router sends spinels to `spinel_build.py`/`spinel_cif.py` (special sublattice handling), everything else to `general_doping.py`. That is a *within-B* split. The *A vs B* split is covered in I1.

---

## Part J — Proof, accuracy, platforms

### J1. "Get me 100 CIFs of different families, test each path, give accuracy results."

I can't run your pipeline or your databases from here, so **I have no accuracy numbers for your system and I will not invent any.** What I give you instead (in `04_*` and `06_*`): the 100-compound test set (10 families × 10), a 20-case doped set, metric definitions, a harness skeleton, a validation-report template, and an agent prompt that builds and runs it. Run it and the report will contain your real numbers.

### J2. List of CIF generation platforms and their accuracy; our accuracy; can we "guarantee" them?

Platforms and published numbers: see `04_*` §Literature. Your accuracy: **unknown until you run the harness.** **Guarantee: no.** You can state a tier (A/B/C, see `01_*` §4) and a validation report. Published match rates for the best generative models on MP-20 are in the 50–80 % range depending on method and number of attempts, and those are for *reproducing known structures* — see caveats.

---

## Part K — XRD to CIF

### K1. If we get a CIF from XRD, how do we convert it so models can use it?

See `05_XRD_TO_CIF.md` for the full pipeline: raw pattern → indexing → space group → structure solution → Rietveld → CIF; and CIF → model-ready `Structure` (ordering partial occupancies, standardising, relaxing with the same relaxer used to build your training data).

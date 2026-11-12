# CIF Pipeline — Full Q&A (Part 2)

Answers grounded in the actual code (`cif_generator/cif_pipeline/`), with file
and line-level references. Proof-of-accuracy results at the end.

---

## Q1. What is a CIF file? What information does it hold?

A CIF (Crystallographic Information File, IUCr standard) is a structured text
format for a crystal structure. It does **not** literally store bond lengths
and angles — it stores the *minimal data from which they are computed*:

| Data | CIF tags | Notes |
|---|---|---|
| Unit cell | `_cell_length_a/b/c`, `_cell_angle_alpha/beta/gamma`, `_cell_volume`, `_cell_formula_units_Z` | The lattice itself |
| Symmetry | `_symmetry_space_group_name_H-M` (or `_space_group_IT_number`), `_symmetry_equiv_pos_as_xyz` loop | Space group + full list of symmetry operations |
| Atoms | `_atom_site_label`, `_atom_site_type_symbol`, `_atom_site_fract_x/y/z`, `_atom_site_occupancy`, `_atom_site_U_iso_or_equiv` | Fractional positions, occupancy (partial/doped sites), thermal factor |
| Bonds/angles | sometimes `_geom_bond_*` / `_geom_angle_*` loops | Rarely populated; normally you compute them from positions + cell |
| Bibliography | `_audit_creation_method`, `_publ_author_*`, `_journal_*`, DOI | Who measured/generated it, when |
| Experiment (XRD CIFs) | `_diffrn_ambient_temperature`, `_diffrn_radiation`, `_refine_ls_R_factor_*`, 2θ range | Measurement conditions + refinement quality |

So: positions + cell + symmetry ops ⇒ bond lengths (nearest-neighbour
distances) and angles are *derived quantities*. Our `filter_rules.py`
`check_bond_lengths()` does exactly this derivation to validate generated CIFs.

---

## Q2. DFT CIF vs pymatgen CIF vs XRD CIF — difference and common normalized form

- **DFT CIF (e.g. Materials Project export):** theoretical/computational.
  Relaxed cell (PBE/PBE+U), no experimental metadata, `data_` block is minimal,
  cell is the DFT-relaxed one, energies attached separately.
- **pymatgen CIF:** whatever `Structure.to(fmt="cif")` or `CifWriter(...)` emits
  — a *writer output*, can wrap any Structure (DFT, experimental, generated).
  Our `orchestrator.structure_to_cif()` uses
  `CifWriter(structure, symprec=0.1, refine_struct=True)` — i.e. it re-derives
  the space group and idealizes Wyckoff coordinates.
- **XRD CIF (e.g. COD/ICSD):** experimental. Contains measurement metadata,
  refined occupancies (often < 1.0 → disorder), sometimes H atoms, thermal
  ellipsoids, R-factors. Cell is the *measured* one at the measurement
  temperature.

**Common normalized form = a `pymatgen.core.Structure`.** Every path (DFT
download, COD XRD text, CrystaLLM text, doped build) is parsed into
`Structure`, optionally standardized to the primitive cell
(`StructureMatcher(primitive_cell=True, scale=True)` — our
`matching.structures_match`), and re-exported through `CifWriter(symprec=0.1,
refine_struct=True)`. That is the single canonical representation all models
(MACE, XRD simulation, comparison) consume.

---

## Q3. Stage 0 — recognisation.py: what exactly does it recognise?

`recognition.py::recognize_compound_formula` runs **before classification** and
handles, in order of specificity:

1. **Explicit molecular mappings** — `"co2"` → `CO2` (prevents cobalt-dimer `Co2`).
2. **Abbreviations** — `LSMO → La0.7Sr0.3MnO3`, `YBCO`, `BSCCO`, `PZT`, `NMC`,
   `LLZO`, `GDC`, … (COMMON_ABBREVIATIONS dict, checked *first* so acronyms
   are never misparsed as dummy elements).
3. **All-caps case fix** — `"NACL"` would parse as fake "N + Ac + L"
   (aluminium carbon nitride); case-normalization is tried *before* trusting
   the parse.
4. **Mineral/common names** — `"hematite" → Fe2O3`, `"table salt" → NaCl`,
   `"rutile" → TiO2`, `"perovskite" → CaTiO3`, longest-phrase-first sliding window.
5. **Direct parse** + **fictitious-element guard**: pymatgen invents placeholder
   species for nonsense symbols; `_fictitious_elements()` checks
   `isinstance(el, Element)` (type identity, NOT `el.Z` — hashing is randomised
   per process) so typos can never enter.
6. **Cleaned parse** — Unicode sub/superscript digits (`₀→0`), hydrate
   separators (`·5H2O` stripped), trailing `(s)/(aq)/(l)/(g)`.
7. **`1-x / x=` algebraic resolution** — `La1-xSrxMnO3, x=0.3 → La0.7Sr0.3MnO3`.
8. **Sentence extraction** — `"LaMnO3 doped with 30% Sr"` → extract `LaMnO3`.
9. **Case reconstruction** — `limno4 → LiMnO4` by backtracking segmentation of
   the letters into valid element symbols + charge-balance scoring
   (`_score_formula_candidate` gives +50 if `oxi_state_guesses` succeeds, −30
   for radioactive elements).
10. **Ask user** fallback; else explicit `success=False` with the full warning trail.

**Charge balancing at Stage 0?** Recognition itself doesn't judge charge
balance — it guarantees a *parseable, real-element* formula. Charge plausibility
is scored in case-fixing and checked properly in `filter_rules.check_charge_balance`
for generated candidates.

### Can we add an LLM API at Stage 0 without disturbing the workflow?

Yes — cleanly, because Stage 0 is a pure function returning `RecognitionResult`.
Insert the LLM as **strategy 9.5, before ask_user**:

```python
# recognition.py — add one strategy between case normalization and ask_user
llm_formula = llm_resolve(raw_input)          # new optional callable
if llm_formula and _try_parse(llm_formula):   # SAME validity gate as everything else
    return RecognitionResult(..., method="llm_resolved", ...)
```

Rules that keep it safe:
- The LLM's answer must pass the **same `_try_parse` gate** (real elements,
  parseable) — a hallucinated formula cannot enter the pipeline.
- Make it injectable (`recognize_compound_formula(raw, ask_user, llm_resolve=None)`)
  so CLI/offline runs stay deterministic and dependency-free.
- Cache LLM responses (input → formula) so repeated queries don't re-pay latency.
- Keep the rule tables as the source of truth; the LLM is the *fallback for
  anything not in the tables*, and its answers should be written back into
  `COMMON_ABBREVIATIONS`/`COMMON_NAMES` after review (self-growing knowledge base).

---

## Q4. Stage 1 — doped vs undoped classification, and site preference

`classify.py::classify_compound` is **multi-level, stop at first confident answer**:

- **Level 0:** algebraic notation `La(1-x)Sr(x)MnO3` + `x=0.25` (asks for x if missing).
- **Level 1:** explicit UI hint (`is_doped_hint`) — trusted outright.
- **Level 2:** natural-language phrasing — `"doped with Sr"` / `"Sr-doped"` /
  `"Sr doping of"` with optional `%`; "Undoped X" correctly returns undoped
  because "Un" fails `Element("Un")` validation.
- **Level 3:** formula-shape heuristic — `_has_fractional_site_occupancy`
  (non-integer coefficients like `La0.7…` = "point values") **plus**
  `_looks_like_classic_doping_pattern` (fractional species sum to ~an integer
  → single co-doped site, e.g. `Co0.05Cu0.9Ni0.05Fe2O4`). This distinguishes
  doping from natural non-stoichiometry (`Fe0.95O`).
- **Level 4:** genuinely ambiguous → ask the user ("Doped (substitutional)" /
  "Non-stoichiometric / undoped").

If doped, `_infer_doping_from_stoichiometry` reconstructs
**host formula + host site + dopant + fraction + co-dopants** directly from the
point values (e.g. `Fe1.9Ti0.1O3 → host Fe2O3, dopant Ti, fraction 0.05`),
then `detect_structure_type` + `intent.py` enrich the `DopingSpec`
(spinel A/B sublattices etc.) — **family is read from the undoped HOST, not the
doped formula** (doping changes the cation count; the host keeps true
`AB2O4`-type stoichiometry).

**Is site preference decided by Shannon radius + CFSE + atomic radius?**
Yes — `site_preference.py` is the single source of truth and uses:
1. **Shannon effective ionic radii** `(element, CN, oxidation state)` table (1976),
2. **CFSE / OSPE** — Dunitz–Orgel octahedral site preference energies per d-count
   (d³ = 158.2 kJ/mol maximum, d⁵ high-spin = 0, d⁸ = 86.2, d⁹ Cu²⁺ with JT note …),
3. **Pauling electronegativity** (covalency arguments),
4. **Structure-type-specific tables** (`SPINEL_SITE_TABLE`,
   `PEROVSKITE_SITE_TABLE`) with preference strength
   strong / weak / none / unknown — anything below *strong* is asked, never guessed
   (e.g. Cu in spinels is deliberately "weak" because inversion spans 0.70–1.00).
Plus Goldschmidt tolerance factor and Vegard lattice estimation downstream
(`geometry.py`).

**Why is charge handled AFTER site preference, not before?**
Because charge bookkeeping depends on the site decision: once we know the
dopant occupies, say, the spinel B-site (octahedral) as Fe³⁺→Co³⁺, we know the
charge mismatch to compensate (vacancy_cation / vacancy_anion / codopant /
redox — the A7 stage of `general_doping.py`). Site choice needs *geometry +
crystal-field chemistry first* (radius match, CFSE), and the resulting charge
deficit is a *consequence* of that choice. Deciding charge first would force a
compensation scheme before knowing where the ion even sits. (The only
charge-aware part of site selection is that charge balance *scoring* helps pick
the best case-corrected formula — that's Stage 0/1, before any structure exists.)

---

## Q5. Stage 2 — what does normalization do?

`matching.py` encodes one key decision:

- **Undoped:** reduce to the canonical formula — `Fe2O3`, `Fe4O6`, `FeO1.5`
  all become search key `Fe2O3`. Formula-unit multiplicity carries no chemical
  meaning. Every reduction is recorded in `FormulaMultiplicityInfo`
  ("you typed Fe4O6 = 2× the reduced formula Fe2O3") and shown in the UI.
- **Doped:** **never reduced.** `La0.7Sr0.3MnO3` stays as-is — the fractional
  site occupancy IS the chemistry. Matching against database records uses the
  **site-occupancy ratio** dopant/(dopant+host) computed from raw atom counts,
  with ±3% tolerance — so `La0.7Sr0.3MnO3` and scaled-integer `La7Sr3Mn10O30`
  both match (`doped_formulas_match`).

So Stage 2 does *both* of your guesses depending on path: balanced reduced unit
cell for undoped, preserved doped composition for doped — and it never does it
invisibly (`NormalizationTrace` attached to every result).

---

## Q6. Stage 3 — checking MP/OQMD/JARVIS/COD, duplicates, timing

**How each source is checked** (`search_external.py`):
- **MP** — `mp-api` MPRester (needs `MP_API_KEY` in `.env`), formula or mp-id;
  whole call wrapped in a 90 s daemon-thread deadline because the client has no
  timeout argument (it once stalled an audit for thousands of CPU-seconds).
- **OQMD** — public REST `oqmdapi/formationenergy`, `element_set=A,B,C` filter
  (AND semantics), **client-side exact element-set verification** because the
  filter is "must contain", 2 retries, 8 s timeout.
- **JARVIS** — local jarvis-tools DFT-3D dataset, indexed once (formula → entries)
  after the first ~1.5 GB figshare download; then O(1) lookups.
- **COD** — direct COD-ID lookup or Hill-notation formula search + text fallback,
  then **every candidate CIF is fetched and its formula verified**; max 6 CIF
  fetches per query (rate-limit sanity); `is_theoretical` flag preserved.

**Parallelism — honest status:** today the four queries run **sequentially**
(`all_matches += MP; += OQMD; += JARVIS; += COD`). "Parallel" is the intent, not
the current implementation. Because each source is already an independent
function returning a list, converting to parallel is ~10 lines:

```python
from concurrent.futures import ThreadPoolExecutor, as_completed
with ThreadPoolExecutor(max_workers=4) as ex:
    futs = [ex.submit(_query_materials_project, key, api_key),
            ex.submit(_query_oqmd, key), ex.submit(_query_jarvis, key),
            ex.submit(_query_cod, key)]
    for f in as_completed(futs):
        all_matches += f.result()
```

**How duplicates are avoided:**
- COD: `seen_files` set + mandatory formula verification of each fetched CIF.
- Doped queries: `doped_formulas_match` tolerance filter across all sources.
- Structural duplicates: `StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5)`
  (`matching.structures_match`) is available and used where structures are compared.
- Across sources: `disambiguate_polymorphs` keeps every hit — nothing is
  silently dropped or double-counted; the UI picker shows all of them.

**Timing:**

| Mode | Typical time for one compound's Stage 3 |
|---|---|
| Live API (sequential, today) | ~3–15 s (MP ~1–3 s with key; OQMD ~1–2 s; JARVIS O(1) after first load; COD ~2–6 s incl. CIF fetches) |
| First-ever JARVIS load | + minutes (1.5 GB download, one time) |
| In-house downloaded databases (local index) | **milliseconds** — network latency eliminated |
| Parallel (4 threads) | ≈ slowest single source (~1–6 s), not the sum |

**GPU vs cloud:** Stage 3 is network-bound, so GPU/cloud barely matters there.
Where it matters is Stage 5–6: CrystaLLM sampling and MACE relaxation run
~5–10× faster on a local GPU than CPU; cloud APIs trade latency (seconds per
request) for zero setup.

---

## Q7. Polymorphs — distinguishing feature and `ambiguous_polymorphs`

**Do real databases contain polymorphs?** Yes, plenty — TiO2 (rutile/anatase/
brookite in COD + MP), ZnS (sphalerite/wurtzite), SiO2 (quartz/cristobalite/
tridymite), FeS2 (pyrite/marcasite). MP alone often returns several
`mp-*` entries per formula with different space groups.

**Distinguishing feature:** the **space group / structure** itself. We never
compare formulas only — `disambiguate_polymorphs` groups hits by normalized
space group (`"62" ≡ "Pnma" ≡ "P n m a"` all normalized) and, when no SG was
requested, sorts candidates by **stability**
(`energy_above_hull` then `formation_energy_per_atom`).

**`ambiguous_polymorphs` — UI picker, never auto-picked, what it means:**
when several structurally distinct entries exist and no space group was
requested, the pipeline **surfaces all of them** instead of silently taking the
first. It becomes a hard result only when the user *declined* to pick or the
web callback hasn't returned yet (`source="ambiguous_polymorphs"`, full
candidate list attached). Behaviour by mode:

- **Interactive:** user picks from the stability-sorted list (max 10 shown per
  screen, full count preserved).
- **Non-interactive (batch/API):** defaults to the **most stable polymorph**
  (lowest energy above hull) — but the complete sorted candidate list is always
  attached to `PipelineResult.candidate_matches`, so the UI can still offer the
  picker afterwards. A requested space group that no entry matches is never
  silently substituted — it's surfaced as a decision.

---

## Q8. The internal database.py and caching

- **Pipeline side:** `search_internal.py::_query_internal_db` is an honest
  **stub (returns [])** with a documented TODO — wire it to your store
  (Postgres/Mongo) returning one `SearchMatch` per stored polymorph, with
  `source_url` pointing into your own UI. Matching rules are shared with
  Stage 3 via `matching.py`, so internal and external can never disagree about
  "same compound".
- **App side:** `backend/database.py` + `db_models.py` is the existing
  application database (users, records) — the natural backing store to connect.
- **Caching today:** `mp_cache/` holds Materials Project responses;
  JARVIS is cached by jarvis-tools after the first download; CrystaLLM model
  and MACE calculator are process-level caches (`_CRYSTALLM_MODEL`,
  `_MACE_CALC_CACHE`). Recommended addition: store every final CIF in
  `05_stage4_internal_db/` + the DB, keyed by reduced formula + space group +
  occupancy ratio, so repeat queries answer in milliseconds.

---

## Q9. Doped path A — doping_spec, base compound, CrystaLLM parent, site preference, charge order, disordered occupancy, filter rules

**Flow (path A, mature spinel path):** `DopantRequest → dopant_pipeline.generate_doped_cif`:
1. `family.py::classify_family` — base family + site roles (A/B/anion/mobile).
2. Parent CIF from **external DBs first** (orchestrator
   `resolve_parent_structure`), **CrystaLLM generation only if not found** —
   and CrystaLLM is the component that predicts/produces a symmetry-consistent
   CIF (prompt can be space-group-conditioned; final SG re-verified post-relax).
3. `regime.py` — normal/inverse/mixed/distorted + inversion λ + Jahn–Teller.
4. `fractions.py` + `supercell.py` — neat fraction → integer supercell.
5. `representation.py` — VCA / ordered / SQS / ensemble / cluster-expansion.
6. Build + `verify()` + independent checks + provenance.

**site_preference.py's role here:** Shannon radius match (size mismatch
ranking), CFSE/octahedral-site preference, coordination chemistry — feeding
`recommend_site()` / `recommend_spinel_site()` / `recommend_perovskite_site()`.

**Why charge comes after site preference** — see Q4 (site determines the
charge mismatch; compensation options depend on the occupied site).

**Disordered occupancy** = one crystallographic site shared by host + dopant
with fractional occupancies (e.g. La₀.₇Sr₀.₃ on the A-site). **How MACE handles
it: it doesn't relax it** — `relax.py` detects
`not structure.is_ordered` and **skips force relaxation**, preserving the host
lattice geometry, determining the space group, and returning
`relaxation_skipped=True` with status "UNKNOWN (disordered solid solution
preserved)". That's why VCA/doped CIFs with fractional sites are never
force-relaxed; ordered SQS/supercell snapshots *are* (they're ordered).

**Filter rules for the doped path** (`validate_doped_structure`, deliberately
separate from the Stage-5a batch filter): no dedup (single structure), no full
symmetry re-check, **occupancy-sum check** (host_fraction + dopant_fraction ≈
1.0), and bond-length checking **scoped to the doped site's neighbours** — the
only region that changed.

**Fractional occupancies** = the site is statistically shared; in a CIF each
`_atom_site` carries `_atom_site_occupancy` < 1 per species. We take care of
them by (a) never reducing them in normalization, (b) occupancy-sum
validation, (c) keeping them intact through VCA output, (d) expanding to an
ordered SQS/ordered cell when an atomistic relaxation or ML property
prediction is actually needed.

---

## Q10. Undoped path — prompt, space group, temperature/top_k, fmax, convergence, SG analyser, recompute loop

**How the prompt is built** (`generate.py::_build_crystallm_prompt`): the
CrystaLLM-native format, exactly like the official `make_prompt_file.py`:
```
data_{formula}\n                              # formula sorted by electronegativity (pymatgen Composition.formula)
{atomic_props_block}\n                        # only when a space group is requested
_symmetry_space_group_name_H-M {sg}\n
```
So the prompt comes from **pymatgen's electronegativity-sorted composition +
(optional) user-requested space group** — nothing else.

**How do we know the space group?** Two cases:
- User specifies it → the prompt conditions CrystaLLM on it, AND post-relaxation
  candidates that don't match are rejected (no silent substitution).
- No specification → CrystaLLM samples freely; the final space group is
  **determined AFTER relaxation** by `SpacegroupAnalyzer(relaxed, symprec=0.1)`
  (spglib) in `relax.determine_final_space_group`. MACE never chooses symmetry —
  it only moves atoms; relaxation can reveal higher symmetry, so the
  pre-relaxation label is never trusted.

**Multiple combinations:** if converged candidates land in different space
groups, all distinct groups are surfaced to the user (grouped by best energy)
rather than silently returning the lowest-energy one across symmetries.

**Temperature:** sampling softmax temperature for CrystaLLM token generation.
Start 0.7; the feedback loop raises +0.15 (cap 1.5) when the dominant failure is
`bond_length` or `duplicate` (model stuck in one bad basin → explore more);
`symmetry` failures suggest space-group-conditioned prompting instead.
**top_k=10:** at each token, sample only from the 10 most likely tokens —
limits wild token choices; higher top_k = more diversity, lower = more fidelity.

**fmax and how we control it:** `fmax = 0.05` (eV/Å) is the ASE optimizer's
convergence criterion — relaxation stops when the **maximum norm of the atomic
forces** ≤ fmax (`opt.run(fmax=fmax, steps=max_steps)` with FIRE + ExpCellFilter
so cell shape/volume relax together). Set via `relax_with_mace(structure,
fmax=0.05, max_steps=200)` and `DopantRequest.relax_fmax`.

**MACE model — code and math:** MACE-MP-0 is a message-passing neural network
potential: atoms → per-atom energies εᵢ from local environments (cutoff,
spherical harmonics, message passing layers), total
`E = Σᵢ εᵢ(R, Z)`; forces are exact autograd derivatives
`Fᵢ = −∂E/∂Rᵢ` (Hellmann–Feynman-consistent for the ML potential). The
relaxation is energy minimization `min_{R,cell} E(R)` — **converging**
technically means: (i) mathematically, ∇E ≈ 0 at a local minimum — here
operationalized as `max‖Fᵢ‖ ≤ fmax`; (ii) numerically, finite energy/forces
(NaN/inf = optimizer divergence, guarded explicitly), reached within
`max_steps=200` FIRE iterations. Convergence ≠ global minimum — it's a local
minimum from CrystaLLM's starting geometry.

**Space group analyser:** pymatgen `SpacegroupAnalyzer` (spglib), symprec 0.1,
run on the *relaxed* structure every time; result stored as
`final_space_group` on the RelaxResult.

**Recompute loop (`generate_with_feedback_loop`):** `max_iterations = 5`
(orchestrator default), `samples_per_iteration = 25`. Loop condition handling:
- no survivors → diagnose dominant failure → adjust temperature → next iteration;
- survivors but none converged → consider more MACE steps / looser fmax;
- converged but none in requested SG → continue (never substitute);
- success → return lowest-energy converged candidate;
- after max_iterations → `source="failed"` **with the full diagnostics_history**
  (per-iteration counts of parse/bond/symmetry/charge/duplicate failures and
  examples).

**matminer?** Not used in this loop — filtering/validity uses pymatgen only
(`Composition`, `StructureMatcher`, `SpacegroupAnalyzer`). matminer could be
added later as extra featurization, but nothing in the loop depends on it.

---

## Q11. Why two doped blocks (path A vs path B)?

Two engines because two problems:

- **Path A — `dopant_pipeline.py` + `intent.py` + `spinel_build.py` + `spinel_cif.py`:**
  the **spinel family** with real sublattice physics — A/B site assignment,
  normal/inverse/mixed regime, inversion λ, Jahn–Teller tetragonal strain,
  neat-fraction supercells. Mature, tested, handles VCA-vs-ordered output.
- **Path B — `general_doping.py`:** the **universal 11-stage engine (A0–A11)**
  for *any* non-spinel parent: scope router (ionic/metallic/covalent, refuses
  disordered/molecular), Wyckoff-orbit analysis, dopant spec + oxidation-state
  gate, candidate ranking (size mismatch, charge mismatch, BVS deviation),
  charge bookkeeping & compensation, integer supercell search (min image ≥ 10 Å,
  max atoms 560), dispersed/farthest-point placement, 5 independent
  post-build verifications, provenance-tagged P1 CIF.

One block can't cleanly express spinel sublattice logic AND arbitrary Wyckoff
orbits without becoming unreadable — the split keeps each rule set testable
(the spinel path has its own regression tests, e.g. Cu's deliberate weak
B-site preference).

---

## Q12. regime.py — inversion λ, Jahn–Teller (after family.py)

`family.py::classify_family` first identifies the base family + site roles.
Then `regime.py` decides **which cation sits on which sublattice**:

- Inversion parameter λ = fraction of the divalent cation M on the octahedral
  B-site: `A: M(1−λ) Fe(λ)`, `B: M(λ) Fe(2−λ)`.
  λ=0 → normal (ZnFe₂O₄), λ=1 → inverse (NiFe₂O₄), 0<λ<1 → mixed
  (CoFe₂O₄, MgFe₂O₄). `decide_regime` returns **all literature scenarios**
  (bracket) when the literature gives a range — never a single guessed λ.
- **Jahn–Teller:** `detect_jahn_teller` flags cooperative JT cations —
  Cu²⁺ (d⁹, tetragonal I4₁/amd, c/a ≈ 1.06) and high-spin Mn³⁺/Cr²⁺ (d⁴) —
  which forces the distorted/tetragonal path (`symmetry_paths.py` applies the
  tetragonal strain) instead of assuming cubic.
- `inversion_to_sublattices` converts λ to an explicit A/B population dict,
  e.g. NiFe₂O₄ λ=1 → A={Fe:1.0}, B={Ni:1.0, Fe:1.0}.

---

## Q13. Supercell multiplier, VCA/SQS in enumeration, Ewald Monte-Carlo, stoichiometry, and what kind of CIF we produce

- **Supercell multiplier:** `fractions.resolve_neat_fraction` converts the
  requested dopant fraction (e.g. 0.05) into an **integer supercell** so the
  composition is realizable with whole atoms, reporting `x_target` / `x_real` /
  error. `supercell.py` then chooses the transformation via **Hermite normal
  form enumeration**: among all integer 3×3 matrices with det = k, pick the one
  maximising the shortest lattice vector (true nearest self-image distance —
  diagonal (n,n,n) cells are often badly skewed; the audit found 5.9 Å vs a
  reachable 10.2 Å for an fcc spinel). Caps: `_MAX_HNF=2500`, min image ≥ 10 Å,
  max_atoms 560.
- **VCA** (virtual crystal approximation): the **ensemble-average cell** —
  dopant site carries fractional occupancy (La₀.₇Sr₀.₃ on one site). Best when
  diffraction is the application ("diffraction measures the ensemble average")
  or when you want one cheap DFT cell. No discrete candidates to score; no
  supercell self-image applies.
- **SQS** (special quasirandom structures): several **statistically-correct
  ordered snapshots** reproducing the disordered average — needed when a real
  interatomic potential (MACE) must relax atoms, since force fields need
  ordered cells. Default for multiple dopants (`representation.choose_technique`).
- **Ewald Monte-Carlo** (`ordering.py`): for *ordered* doping outcomes — build a
  candidate pool of orderings, fit a **cluster expansion**, then run
  **simulated annealing / Monte Carlo** over the pool with an energy function:
  fast **Ewald summation with formal charges** as a *surrogate pre-filter*
  (explicitly flagged: unscreened Ewald overstates real energy differences —
  pre-filter only), or a real **MACE single-point** energy function
  (`mlip.make_mace_energy_fn`) for the final ranking.
- **Stoichiometry check:** every candidate/doped build is verified against the
  target composition; occupancy sums ≈ 1.0; `spinel_cif.py` even does a
  **CIF readback check** (write → re-parse → compare) as the optional final gate.
- **DFT CIF or XRD CIF?** We generate **DFT-style, relaxation-ready CIFs**
  (MACE-relaxed geometries, symmetry re-derived, provenance attached). They are
  directly usable as DFT inputs and can be *compared* against XRD —
  `site_analysis.py` can simulate XRD peaks from our structure and compare with
  measured patterns. They are not raw experimental XRD refinements.

---

## Q14. Proof of concept — 100 CIFs, every path tested, accuracy results

**Offline audit (runs anywhere, no API keys/GPU):** `scripts/cif_accuracy_audit.py`
tests **100 compounds across 7 blocks** (plain formulas from every family —
rocksalt/perovskite/spinel/rutile/garnet/fluorite/olivine; abbreviations;
minerals; case fixes; conversational sentences; doped stoichiometry incl.
algebraic notation; extra families) through Stages 0/1/2 with ground truth.

**Measured results** (see `cif_files/11_reports/validation_results.md` + CSV):

| Stage | Accuracy |
|---|---|
| Stage 0 recognition | **100/100 (100%)** ✅ after fix (was 99% before) |
| Stage 1 classification (doped/undoped) | **100/100 (100%)** |
| Stage 1 doping spec (host/dopant/fraction) | filled and correct for all checkable doped cases |
| Stage 2 normalization | **100/100 (100%)** |

**Bug found by the audit — now FIXED:** `La0.7Sr0.3MnO3 perovskite` was
recognised as **CaTiO3** — the mineral-name sliding window matched the word
"perovskite" before the embedded formula was extracted. Fix applied in
`recognition.py`: sentence extraction now runs **before** the common-name
window (an embedded explicit formula outranks a generic name word). After the
fix the same input resolves to `La0.7Sr0.3MnO3`, doped, host LaMnO3,
dopant Sr, x=0.30. 5 apparent "failures" were false alarms —
`ZrPbO3` ≡ `PbZrO3`, `Fe2NiO4` ≡ `NiFe2O4` (pymatgen electronegativity ordering;
composition-equality comparison fixed the checker).

**Online-stage proof plan (Stage 3 + generation + relaxation):** the same
harness extends to full `run_pipeline()` once configured:
1. 100 ground-truth compounds × `{MP, OQMD, JARVIS, COD}` → expect known
   structures; verify with `StructureMatcher` fit + space-group equality.
2. 20 not-in-database formulas → CrystaLLM generate → filter → relax →
   SG + bond-length + charge-balance validation; record per-iteration
   diagnostics from `diagnostics_history`.
3. 15 doped cases → path A (spinel) + path B (general) → verify composition,
   occupancy sum, site assignment, SG.
Accuracy is then reported per stage, per family, per source — the audit CSV
already has the per-case schema (`stage0_ok / stage1_ok / stage1_spec_ok /
stage2_ok`).

---

## Q15. CIF-generating platforms and their accuracy — and how we guarantee ours

**Databases (curated, validated structures):**

| Platform | Type | Coverage / notes | Typical accuracy |
|---|---|---|---|
| ICSD | experimental XRD | ~290k entries, subscription | gold standard for measured structures |
| COD | experimental XRD | open, public-domain, ~500k entries | good; some entries flagged theoretical |
| Materials Project | DFT-relaxed (GGA/GGA+U) | ~150k structures, formation energies, E_hull | high internal consistency; lattice params typically within ~1–2% of experiment |
| OQMD | DFT | ~1M entries | same class as MP |
| JARVIS-DFT | DFT (OptB88vdW) | ~75k entries | same class; rich property set |
| AFLOW | DFT | ~3M entries | same class |

**Generative models (create new CIFs):**

| Model | Method | Reported validity of generated CIFs |
|---|---|---|
| **CrystaLLM** (what we use) | LLM/GPT autoregressive on CIF text | high syntactic validity after tokenization + standardization; physical validity enforced by our filter+relax loop |
| MatterGen (Microsoft) | diffusion on labelled graphs | SOTA property-guided generation |
| CDVAE | VAE + diffusion | solid baseline |
| DiffCSP | diffusion on CSP space groups | strong space-group control |

(Reported numbers vary by metric — "valid CIF" vs "novel + stable vs hull" —
so treat them as order-of-magnitude; the point of our pipeline is that we
never trust raw generation.)

**Our own accuracy (measured today):** Stage 0 **99%**, Stage 1 **100%**
(given recognition success), Stage 2 **100%** — `11_reports/accuracy_audit_offline.md`.

**How we guarantee CIF quality here (the guarantee chain):**
1. Recognition can't accept fake elements (type-identity guard) or wrong case
   (scored segmentation).
2. Doped normalization never silently alters composition (±3% occupancy ratio).
3. Every generated candidate passes compound-type-aware bond-length + symmetry +
   charge-balance filters (e.g. oxide minimum bond = 0.65 × Σr_covalent).
4. Every accepted structure is MACE-relaxed to fmax ≤ 0.05 eV/Å (or explicitly
   flagged skipped for disordered cells) — garbage geometries fail to converge
   and are rejected, NaN guards catch divergence.
5. Space group is re-derived **after** relaxation; requested SG is honored
   strictly.
6. Everything ambiguous (polymorphs, sites, co-dopants) is surfaced to the user,
   never silently narrowed.
7. Provenance (source, record id, URL, energies, SG, reliability flag)
   accompanies every result; failures land in `10_errors/` with the full trail.

---

## Q16. If we get the CIF from XRD, how is it converted for the models?

Already the pipeline's normal path (COD *is* XRD data):

1. **Parse:** `pymatgen.core.Structure.from_str(cif_text, fmt="cif")`
   (or `CifParser`) → Structure; partial occupancies preserved as disordered
   sites.
2. **Standardize:** `StructureMatcher(primitive_cell=True, scale=True)` for
   comparisons; `CifWriter(symprec=0.1, refine_struct=True)` when re-exporting —
   this symmetrizes and idealizes Wyckoff coordinates, producing the same
   normalized form as DFT-derived structures (Q2).
3. **For MACE/force-field use:** disordered sites can't be relaxed —
   `representation.py` builds an **ordered representative** (ordered snapshot /
   SQS / supercell) from the occupancy specification; only then is relaxation run.
4. **Validation bridge:** bond lengths/angles are recomputed from coordinates
   (`filter_rules.check_bond_lengths`), symmetry re-derived with spglib, and
   `site_analysis.py` can generate simulated XRD peaks from the converted
   structure to cross-check against the original measured pattern — closing the
   experimental↔computational loop (your "Experimental CIF comparison" module).

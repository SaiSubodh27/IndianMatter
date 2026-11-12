# The CIF Pipeline Explained — Every File, Every Technique, Every Check

One document answering: **what code is responsible for what, how do we check things,
and what do terms like VCA / SQS / Ewald actually mean.**

Code location: `E:\IndianMatter\cif_generator\cif_pipeline\` (45 modules).
This document never contains code — it explains it. Per-stage maps: `cif_files\0N_*\_CODE.md`.

---

## PART A — How a request flows through the pipeline

```
user text ("hematite doped with 5% Ti")
   │
   ▼
[recognition.py]          Stage 0  text → clean formula "Fe2O3"
   ▼
[classify.py]             Stage 1  doped? undoped? → branch
   ▼
[matching.py]             Stage 2  canonical search key
   ▼
[CACHE check: cache.py]   S5       ran this before? → instant answer
   ▼
[search_external.py]      S6       MP/OQMD/JARVIS/COD — existing CIF?
   ▼  found → polymorph picker → done (no generation needed)
   ▼  not found
[generate.py]             S7       CrystaLLM invents candidate structures
   ▼
[filter_rules.py]         S8       reject nonsense candidates
   ▼
[relax.py]                S9       MACE relaxes survivors to their energy minimum
   ▼
[doping path]             doping.py / dopant_pipeline.py / representation.py
   ▼
[validate.py]             S10      final physical sanity gate
   ▼
[formatting.py]           export   CIF file with provenance comments
```

---

## PART B — The techniques (what the fancy words mean)

### VCA — Virtual Crystal Approximation
**What:** replace a site with ONE averaged atom. Doping 25% Ni into MgO gives a site that
is "75% Mg + 25% Ni" — a fractional atom with averaged properties.
- **Code:** `doping_toolkit.py: make_vca()`, production chooser `representation.py`
- **Good for:** quick looks, XRD-style average structures (XRD sees averages!)
- **Bad for:** anything downstream needing whole atoms — MACE relaxation refuses it,
  CHGNet property prediction refuses it (backend returns HTTP 422 E1101).
- **Pipeline behaviour:** VCA output is tagged `representation="VCA"`, `is_ordered=False`;
  with `ordered_output=True` the orchestrator converts it to an ordered supercell via
  Ewald enumeration before relaxing (200-atom cap, else E914 warn).
- **Trap we fixed:** `replace_species({"Mg": ...})` silently no-ops on `Mg2+` sites —
  element keys don't match oxidation-decorated species. `make_vca` now keeps oxi states.

### SQS — Special Quasi-random Structure
**What:** an ordered cell that *mimics a random alloy*. A true 25% random alloy doesn't
exist on a finite lattice; SQS picks the small ordered arrangement whose pair/triplet
correlations best match random. "The most random-looking legal arrangement."
- **Code:** `doping_toolkit.py: make_sqs()` (icet; **not installed on this PC** — needs
  C++ build tools; the test is skipped honestly), production `representation.py: build_sqs()`
  with Warren-Cowley short-range-order scoring.
- **Good for:** realistic solid solutions, property prediction on disordered ceramics.

### Enumeration
**What:** build EVERY distinct arrangement of dopants on the sublattice. 2 Ni among 4 Mg
sites = 6 raw choices but only **2 symmetry-distinct** (the rest are rotations/reflections).
- **Code:** `doping_toolkit.py: enumerate_orderings()` (pure Python + StructureMatcher
  dedupe; refuses past 20 000 raw configs — use SQS or MC above that).
- **Good for:** exact ground state in small cells.

### Ewald summation / Ewald Monte Carlo
**What:** the exact electrostatic (Coulomb) energy of a periodic crystal. Ewald MC =
swap dopant positions randomly, accept if the Ewald energy drops (Metropolis rule),
anneal temperature — lowest-energy ordering wins.
- **Code:** `doping_toolkit.py: ewald_energy()`, `ewald_monte_carlo()`,
  `order_vca_ewald()` (pymatgen's ranked version); production surrogate `ordering.py`
  (cluster expansion + MC); spinel-specific ranking in `spinel_build.py`.
- **Limits (stated honestly):** Ewald is electrostatics only — no strain, no covalency.
  Always re-rank the top few orderings with MACE. The MC temperature scaling is a search
  heuristic, not a calibrated Metropolis.

### Site-preference physics (which sublattice takes the dopant?)
| Tool | Meaning | Code |
|---|---|---|
| **Shannon mismatch** | size fit of dopant vs host ion (Ta⁵⁺ in Zr⁴⁺ site: −11% = feasible; Al³⁺: −26% = poor) | `site_preference.py`, toolkit `shannon_mismatch()` |
| **CFSE / OSPE** | crystal-field stabilisation energy: d-electrons prefer octahedral or tetrahedral sites (Ni²⁺ OSPE −0.844Δo → octahedral) | `site_preference.py`, toolkit `cfse_ospe()` |
| **Jahn–Teller flag** | certain d-counts (hs d4, d9) strongly distort octahedra — symmetry must be allowed to lower | `regime.py`, toolkit `jahn_teller_flag()` |
| **Inversion λ** | spinel cation distribution: normal (λ=0), inverse (λ=1) | `regime.py`, toolkit `spinel_site_occupancy()` |
| **Charge compensation** | aliovalent doping breaks neutrality → remove/add mobile ions (Ta⁵⁺→Zr⁴⁺ in LLZO removes 0.5 Li per Ta) | `doping.py: _check_charge_compensation`, toolkit `charge_compensation()` |

### Fraction → supercell multiplier
You can't put 0.3 of an atom in a cell. `fractions.py` / toolkit `resolve_neat_fraction()`
find the smallest cell where the fraction becomes whole atoms: x=0.25 needs 4 sites (1/4),
x=0.10 needs 10, x=0.125 needs 8. `supercell.py` then builds that cell (Hermite normal
form search — not just a naive diagonal).

---

## PART C — External database code (Stage S6 in detail)

**File:** `search_external.py` (~700 lines). **Normalization first, search second** —
`normalize_formula_for_search()` (from `matching.py`) produces the canonical key so
"Fe4O6" and "Fe2O3" hit the same records. Then four sources are queried:

| Source | How | Notes |
|---|---|---|
| **Materials Project** | `mp_api.client.MPRester` with `MP_API_KEY` from `.env` (loaded by `config.py`) | official API; returns structure + energy_above_hull; responses cached in `mp_cache\` (repo root) so repeat queries are local |
| **OQMD** | public REST endpoint, no key needed | JSON responses parsed to pymatgen Structures |
| **JARVIS-DFT** | public figshare dump / API via jarvis-tools | no key |
| **COD** | Crystallography Open Database REST | experimental structures; some entries flagged theoretical → `is_theoretical` on `SearchMatch` |

**After search, before anything is used:**
1. **Doped tolerance match** — for doped inputs, `doped_formulas_match()` (matching.py)
   accepts hits within ±3 % occupancy tolerance (La₀.₇Sr₀.₃MnO₃ vs La₀.₆₈Sr₀.₃₂MnO₃ = match).
2. **Dedupe across sources** — `StructureMatcher` collapses duplicates (MP + OQMD + COD
   versions of the same polymorph).
3. **Polymorph disambiguation** — `disambiguate_polymorphs()` (matching.py): multiple
   valid structures (e.g. TiO2 = rutile + anatase + brookite) are NEVER silently narrowed:
   - interactive/web → surfaced to the UI picker (trace warn E701)
   - explicit batch policy (P10) → `orchestrator._pick_by_policy` picks by
     `lowest_ehull` or `experimental_first`, with `default_choice_reason` recorded.
4. **Provenance** — every match keeps source, record_id, source_url (`provenance.py`)
   so any emitted CIF says exactly where it came from.
5. **P9 local mirror** — if env `CIF_LOCAL_MIRROR` points to the SQLite DB built by
   `scripts/build_local_mirror.py`, the mirror is consulted FIRST (zero HTTP on a hit);
   remote APIs are the fallback. `scripts/search_local.py` queries the mirror directly.

**Reliability marker:** DB structures are returned as `source="existing_MP"` etc. with
`is_reliable=True` and `relaxation_status="EXPERIMENTAL (database entry)"` — a found
CIF is trusted more than a generated one, and the result says so.

---

## PART D — All 45 files, one explanation each

### Input & plumbing
| File | What it does |
|---|---|
| `__init__.py` | package entry; exposes the two public entry points: `run_pipeline` (orchestrator) and `generate_doped_cif` (dopant_pipeline) |
| `config.py` | reads `.env` once (MP key, CrystaLLM checkpoint, LLM settings, MACE model/device) — no other module touches env vars directly |
| `user_interaction.py` | the `ask_user` callback abstraction — the pipeline can ask the user a clarifying question at any decision point (web: non-blocking handler; CLI: input(); batch: returns None = never guess) |
| `main.py` | CLI demo entry (`python -m cif_pipeline.main`) |
| `batch_processor.py` | batch testing/processing engine — run many inputs through the pipeline and collect results |
| `models.py` | the shared dataclasses every stage speaks: `RecognitionResult`, `CompoundQuery`, `DopingSpec`, `SearchMatch`, `PipelineResult` (+ P1 `trace`, P4 `validation_report`, P5 `is_ordered`/`representation`, P10 `default_choice_reason`) |
| `trace.py` | P1: `StepRecord`/`Trace`/`PipelineError`/`ErrorCode` enum (E101–E1101, per docs/01 error table) — every stage records status + milliseconds + error code |
| `cache.py` | P2 result cache: L1 in-process TTLCache (512 entries, 1 h) + L2 MongoDB `cif_cache`; version-bound sha256 keys; never caches failures; CLI `python -m cif_pipeline.cache stats\|purge` |
| `provenance.py` | structured audit-trail logger (method, source URL, energies) so every CIF answer can say where it came from |
| `formatting.py` | number-formatting helpers shared by pipeline + API (the project-wide display rule) |

### Recognition (Stage 0)
| File | What it does |
|---|---|
| `recognition.py` | 10 ordered strategies: mapping → abbreviation → all-caps → direct → cleaned → x-notation → sentence extraction → common/mineral names → **LLM fallback** → ask user. Every candidate gated by `_try_parse` (parseable, real elements only) |
| `recognition_llm.py` | P3: strict-JSON Groq/OpenAI-compatible fallback. OFF unless `LLM_RECOGNITION=on`; sha256 result cache; 5 s timeout / 1 retry; rejects fictitious elements ("Xx2O3" parses in pymatgen as DummyElements — we check against real ones); answers labelled `llm_suggested` + `needs_confirmation=True` — orchestrator STOPS instead of continuing silently |

### Classification & planning (Stages 1–3, D1–D5)
| File | What it does |
|---|---|
| `classify.py` | doped vs undoped, multi-level reliability order; extracts host / dopant / fraction / site; asks user only when genuinely ambiguous |
| `family.py` | compound family resolution (oxide spinel, perovskite, fluorite…) → bond tolerances and family routing |
| `regime.py` | spinel regime decision: normal / inverse / distorted / mixed + inversion λ + Jahn–Teller handling (D3) |
| `intent.py` | spinel-specific intent classification → structured request builder (the ONLY entry point for the spinel branch of intent) |
| `fractions.py` | awkward dopant fraction → neat, buildable supercell ("0.3 → 3/10 → 10 sites") + reduced-formula math |
| `site_preference.py` | the site-preference knowledge base (Shannon radii, CFSE/OSPE, site rules) — decides WHERE the dopant sits before building (D5) |
| `parents.py` | idealised parent structures (SrTiO3 perovskite etc.) for universal-doping testing |

### External/internal search (Stages 4–5)
| File | What it does |
|---|---|
| `search_external.py` | the 4-database search — full detail in PART C above |
| `search_internal.py` | internal-DB search stub — returns [] (disabled by your decision; P2 cache replaced it) |
| `reference_fetch.py` | fetches a reference (measured or DFT) CIF for a formula from COD/OQMD/MP, for later XRD-style comparison |

### Generation & doping (Stages 6–7, D6–D9)
| File | What it does |
|---|---|
| `generate.py` | CrystaLLM candidate generation loop with feedback (temperature escalation on repeated failures), NaN guards, post-relax SG re-derivation; P11 additive knobs `temperature`/`top_p`/`top_k` (top_p unsupported by the sampler — recorded, not faked) |
| `representation.py` | the technique CHOOSER: VCA / ordered / SQS / enumerate / ensemble; decides which representation fits the request |
| `doping.py` | doped path A: resolve parent structure → apply dopant with validation (`apply_doping_with_validation`) — used by the orchestrator |
| `dopant_pipeline.py` | doped path B: the public "dopant functional" (`generate_doped_cif(DopantRequest(...))`) used by the webapp; adds charge assessment, mixed-valence split, budget-snapping, CIF tagging, roundtrip check |
| `general_doping.py` | universal doping workflow engine for ANY crystalline parent (the 11-stage engine) |
| `spinel_build.py` | spinel A/B-site plan builder; VCA mode vs ordered supercell ranked by Ewald energy |
| `spinel_cif.py` | IUCr-compliant spinel CIF writer + readback verifier (explicit 8a/16d/32e Wyckoff sites) |
| `supercell.py` | integer supercell search via Hermite normal form (finds compact cells, not just diagonals) |
| `symmetry_matrix.py` | space-group/symmetry-operations analysis for site constraints |
| `symmetry_paths.py` | distorted-lattice paths for Jahn–Teller cations (a cubic Fd-3m spinel cannot describe CuFe₂O₄ — this module bends it correctly) |
| `symmetry_utils.py` | P8 SG sweep: `sg_sweep` (SG at symprec 0.001/0.01/0.05/0.1) + `stable_sg` (longest-run SG + ambiguity flag) — one tolerance can fake higher symmetry |
| `doping_toolkit.py` | tested reference implementations of ALL doped-path techniques (see PART B); every function verified on MgO+Ni, values recorded in `11_reports/doping_toolkit_validation.md` |

### Validation & relaxation (Stages 8–10)
| File | What it does |
|---|---|
| `filter_rules.py` | type-aware bond-length checks + StructureMatcher de-duplication on generated candidates (rejects nonsense before relaxation wastes time) |
| `validate.py` | P4: THE single validation gate — PBC-aware min interatomic distance (0.5 Å hard fail / warn under 0.7×covalent sum), occupancy sums ≤1, composition drift ≤3 % vs target, charge balance (warn-only for metals), SG sweep, volume-per-atom sanity, CIF round-trip. Failures travel in `PipelineResult.validation_report`; E1001 warn on trace |
| `validation.py` | the error/validation VECTOR for a generated CIF (there is no single honest "error %"; this produces the multi-dim picture) |
| `geometry.py` | composition-derived lattice parameter `a` and oxygen parameter `u` for spinel ferrites/aluminates |
| `mesp_check.py` | MESP (electrostatic-potential) & structural-relaxation validator — charge/physics plausibility |
| `site_analysis.py` | measures where the dopant ACTUALLY ended up after build (verification, not prediction) |
| `ordering.py` | cluster-expansion + Monte Carlo ordering surrogate (pre-filter; never a final energy) |
| `relax.py` | MACE-MP-0 relaxation wrapper: FIRE + cell filter, fmax ≤ 0.05 eV/Å, NaN/inf guards, returns converged?/max force/energy; SG re-derived AFTER relaxation (relaxation can shift symmetry) |
| `mlip.py` | MLIP energy routing; refuses VCA (fractional occupancy can't be relaxed as a snapshot) |

### Property hand-off (post-CIF)
| File | What it does |
|---|---|
| `orchestrator.py` | the conductor: cache-first order S1–S10, polymorph policy, P5 ordering step, final SG sweep, every result carries `trace` + `validation_report` + `is_ordered`/`representation` |
| backend `calculator_router.py` | the hand-off to CHGNet property prediction — **422 E1101** for disordered CIFs (fail fast with an actionable message, not a 500) |

---

## PART E — How we check things (the testing story)

| Layer | What proves what | Where |
|---|---|---|
| **Unit tests** (38 passed, 1 skipped) | every P-task acceptance criterion; toolkit techniques on MgO+Ni | `tests\test_trace.py`, `test_cache.py`, `test_p3_p4_p5_p8_p10.py`, `test_doping_toolkit.py` |
| **Offline audit** | 100 ground-truth inputs (plain formulas, acronyms, minerals, sentences, doped stoichiometry): Stage 0/1/2 = **100/100** | `scripts\cif_accuracy_audit.py` → `11_reports\accuracy_audit_offline.md` |
| **Benchmark** | same 100 cases + latency (p50/p95) + determinism (same input twice → same formula, 100/100) | `scripts\benchmark_cif_pipeline.py` → `11_reports\benchmark\` |
| **Live validation** | real runs: MP key (26 Fe₂O₃ hits), MACE relax (NaCl fmax 0.0000), end-to-end doped (La₀.₇Sr₀.₃MnO₃ → Pnma), CrystaLLM load+generate, Sr₃Bi₂O₆ full loop (E903 clean failure: MACE didn't converge at 200 CPU steps) | `11_reports\online_validation.md` |
| **Toolkit validation** | every technique's reference run reproduced, two real bugs found+fixed (VCA oxi-state no-op, Ewald oxi-state crash) | `11_reports\doping_toolkit_validation.md` |
| **Runtime gate** | every exported structure passes `validate.py` before shipping; failures recorded, never hidden | `PipelineResult.validation_report` |

### What is NOT verified (stated every time, never hidden)
- SQS on this PC (icet needs C++ build tools — install it to enable)
- MACE convergence for hard cases on CPU (needs GPU — Colab T4 is the fix)
- CrystaLLM + MACE full loop on GPU
- Mongo L2 cache across restarts (Mongo not running locally; L1-only mode works)
- Frontend badge / 422 in a real browser session
- P6 STEP 2 (doping-engine merge) — analysis done, awaiting your OK

---

## PART F — Where everything lives (two folders, one rule)

- **`cif_generator\cif_pipeline\`** = every runnable `.py`. Edit code HERE.
- **`cif_files\`** = the mirror of "what's going on": per-stage `_README.txt` + `_CODE.md`
  pointing into `cif_generator`, plus all reports. NEVER contains code.
- `scripts\build_code_maps.py` regenerates the maps AND **fails if any pipeline module
  is unmapped** — the documentation can't silently drift from the code.
- See `cif_files\WHY_TWO_FOLDERS.md` for the full rationale.

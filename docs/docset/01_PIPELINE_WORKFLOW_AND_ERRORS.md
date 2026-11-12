# 01 — CIF Generator: Workflow, Steps, Errors, Where to Check

**Read this first.** I only have your architecture docs. I have not seen the code and I cannot run your pipeline.
Every statement is tagged:

| Tag | Meaning |
|---|---|
| **[DOC]** | Stated in your architecture documents. Believe it only as far as the docs are correct. |
| **[VERIFY]** | Plausible, but you must confirm in the real source file before relying on it. |
| **[REC]** | My recommendation / critique. Not a fact about your code. |

---

## 1. The `cif_generator/` folder, in execution order

```
cif_generator/
├── webapp.py                      # STEP 1  FastAPI sub-app mounted at /cif. Entry: POST /cif/api/generate
│                                  #         also: parse-formula, doped-cif, resolve-disambiguation,
│                                  #         symmetry-matrix, mesp-check, batch-process, health
└── cif_pipeline/
    ├── models.py                  # shared dataclasses: PipelineResult, RecognitionResult, DopingSpec,
    │                              #   NormalizationTrace, GenerationDiagnostics  (read this to know every status)
    ├── orchestrator.py            # run_pipeline(): the conductor. Owns the stage order and the final result
    │
    ├── recognition.py             # STEP 2  Stage 0  text -> a clean chemical formula
    ├── classify.py                # STEP 3  Stage 1  doped vs undoped  (+ intent.py, site_preference.py helpers)
    ├── intent.py                  #         user-intent hints (e.g. spinel sublattice intent)
    ├── matching.py                # STEP 4  Stage 2  normalize_formula_with_trace; also polymorph grouping,
    │                              #         doped_formulas_match(tol=0.03)
    ├── search_internal.py         # STEP 5  Stage 4 in your docs  internal cache/DB   <-- [REC] should run BEFORE step 6
    ├── search_external.py         # STEP 6  Stage 3  MP + OQMD + JARVIS + COD
    ├── user_interaction.py        # STEP 7  ambiguity -> ask-handler (web mode returns None => UI picker)
    │
    ├── generate.py                # STEP 9A UNDOPED: CrystaLLM sampling loop
    ├── doping.py                  # STEP 9B DOPED path A (generic substitution on a parent)
    ├── dopant_pipeline.py         # STEP 9B DOPED path B (structure-aware engine)
    │   ├── family.py              #   spinel / perovskite / garnet / NASICON classifier
    │   ├── regime.py              #   inversion lambda, Jahn-Teller regime
    │   ├── fractions.py           #   x_target -> (x_real, supercell multiplier)
    │   ├── representation.py      #   VCA | ordered supercell | SQS | enumeration
    │   ├── ordering.py            #   Ewald Monte Carlo ordering
    │   ├── mlip.py                #   MACE single-point energies for ranking orderings
    │   ├── spinel_build.py        #   8a / 16d / 32e sublattice builder
    │   ├── spinel_cif.py          #   Wyckoff CIF writer for spinel
    │   └── general_doping.py      #   11-stage engine for non-spinel
    ├── site_preference.py         #   Shannon radii + CFSE + CrystalNN -> where does the dopant go
    │
    ├── filter_rules.py            # STEP 10 physical-plausibility gate (bond lengths, charge, occupancy)
    ├── relax.py                   # STEP 10 MACE-MP-0 + FIRE relaxation (relax_with_mace)
    ├── export.py                  # STEP 10 structure_to_cif(symprec=0.1)
    │
    ├── symmetry_matrix.py         # side tool: supercell transformation matrix
    ├── mesp_check.py              # side tool: electrostatic plausibility check
    └── batch_processor.py         # side tool: run_batch_pipeline(cases)   <-- your natural test entry point
```

---

## 2. Step table: what runs, what can fail, what to look at

`source` is the status field on `PipelineResult` **[DOC]**. Values named in the docs: `failed`, `existing_DB`, `ambiguous_polymorphs`, `generated_undoped`. The docs do not name a doped value **[VERIFY: grep `source=` in `models.py`/`doping.py`]**.

| # | Step | File / function | Input → Output | Fails when | Status seen | What to check |
|---|---|---|---|---|---|---|
| 1 | Request | `webapp.py` `POST /cif/api/generate` | `GenerationRequest(formula, doping_spec)` → call `run_pipeline` | empty string; `@` endohedral syntax; `wt%` | `failed` | Request JSON; the parse-formula endpoint should reject these *before* generate |
| 2 | Stage 0 recognition | `recognition.py` `recognize_compound_formula` | raw text → `RecognitionResult.resolved_formula` | fictitious/pseudo element; unresolved `x`; unknown acronym/mineral; ambiguous case (`CO` vs `Co`) | `failed` | `resolved_formula`, which sub-step produced it (log it) |
| 3 | Stage 1 classify | `classify.py` `classify_compound` | formula (+hints) → `(is_doped, DopingSpec)` | non-integer formula wrongly treated as doped (or the reverse) | none — a *wrong branch*, silent | `is_doped`, `DopingSpec.host/dopant/site/fraction`; which rule fired |
| 4 | Stage 2 normalize | `matching.py` `normalize_formula_with_trace` | formula → canonical formula + `NormalizationTrace` | cannot make doped formula integral | `failed` or silent rounding | The trace: every rewrite step |
| 5 | Internal cache | `search_internal.py` `_query_internal_db` | canonical key → stored CIF or miss | stale entry from an old model/pipeline version | — | cache key includes pipeline + model versions |
| 6 | External search | `search_external.py` `search_external_databases` | formula → candidate structures | timeout; `MP_API_KEY` missing; rate limit; COD composition mismatch | `failed` / empty | per-DB hit count + latency, dedup count |
| 7 | Polymorph decision | `matching.py` `disambiguate_polymorphs`, `webapp.py` | candidates → one CIF or picker | >1 distinct structure | `ambiguous_polymorphs` (not an error — a request for input) | candidate list: SG, E_hull, experimental flag, source id |
| 8 | Branch | `orchestrator.py` | no DB hit → `is_doped` routes | — | — | confirm branch taken is logged |
| 9A | Undoped generate | `generate.py` `generate_cif_crystallm` | formula → sampled CIFs → relax → rank | parse error; bond too short; NaN/inf; non-convergence; competing SGs | `generated_undoped`, `is_reliable=False`, or `ambiguous_polymorphs` | `GenerationDiagnostics`: attempts, rejects by reason, final energies, T used |
| 9B | Doped | `doping.py` / `dopant_pipeline.py` | host + dopant spec → doped structure | no parent found; no valid site; charge cannot be compensated; fraction not representable; round-trip stoichiometry mismatch | doped status **[VERIFY]** | `x_target` vs `x_real`, supercell size, representation chosen, charge-balance report |
| 10 | Validate + export | `filter_rules.py`, `relax.py`, `export.py` | structure → CIF string | overlapping atoms; occupancy > 1; composition drift > 3% | `failed` or `is_reliable=False` | `DopedStructureValidation` report; recomputed SG |
| 11 | Hand-off | `CIFGenerationPage.tsx` → `PropertyPredictionPage.tsx` | `cifString` via router state | **disordered CIF breaks CHGNet featurizer** | HTTP 500 downstream | see §5 item 6 |

### "Which step am I in?" — add a step tracker

Today the response only has a final `source`. **[REC]** Add a trace so any failure names its step.

```python
# cif_pipeline/trace.py
import time, functools
from dataclasses import dataclass, field, asdict

@dataclass
class StepRecord:
    step: str            # "S2_recognition"
    status: str          # "ok" | "warn" | "fail" | "skipped"
    ms: float = 0.0
    code: str | None = None      # e.g. "E201"
    message: str = ""
    data: dict = field(default_factory=dict)

class Trace:
    def __init__(self): self.steps: list[StepRecord] = []
    def to_json(self): return [asdict(s) for s in self.steps]

def traced(step_name):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, trace: Trace, **kw):
            t0 = time.perf_counter()
            try:
                out = fn(*a, trace=trace, **kw)
                trace.steps.append(StepRecord(step_name, "ok", (time.perf_counter()-t0)*1e3))
                return out
            except PipelineError as e:           # your own exception type carrying a code
                trace.steps.append(StepRecord(step_name, "fail", (time.perf_counter()-t0)*1e3,
                                              code=e.code, message=str(e)))
                raise
        return wrapper
    return deco
```

Return `trace.to_json()` inside `PipelineResult`. The frontend renders it as a stepper. For live progress use Server-Sent Events from `webapp.py`.

### Proposed error codes **[REC]**

| Code | Step | Meaning |
|---|---|---|
| E101 | 1 | empty input |
| E102 | 1 | unsupported syntax (`@`, `wt%`) |
| E201 | 2 | pseudo/fictitious element |
| E202 | 2 | unresolved variable (`x`) |
| E203 | 2 | unknown acronym/mineral |
| E204 | 2 | ambiguous case normalisation |
| E301 | 3 | classification conflict (hint vs inferred) |
| E401 | 4 | cannot normalise fractional formula |
| E601 | 6 | external API timeout |
| E602 | 6 | missing API key |
| E603 | 6 | COD/DB composition mismatch |
| E701 | 7 | ambiguous polymorphs (needs user) |
| E901 | 9A | no sample passed filters |
| E902 | 9A | relaxation diverged (NaN/inf) |
| E903 | 9A | relaxation not converged |
| E904 | 9A | competing space groups |
| E911 | 9B | parent structure not found |
| E912 | 9B | no feasible dopant site |
| E913 | 9B | charge not compensable |
| E914 | 9B | fraction not representable |
| E915 | 9B | stoichiometry round-trip mismatch |
| E1001 | 10 | validation failed (distance/occupancy/composition) |
| E1101 | 11 | structure disordered → not usable by ML featurizer |

---

## 3. Target flow (what it should look like)

**[REC]** Changes versus your docs are marked ◄.

```
REQUEST
  └─► S2  Recognize (deterministic ► optional LLM fallback, validated by pymatgen)
        └─► S3  Classify (doped?)  — emits confidence + the rule that fired ◄
              └─► S4  Normalize (canonical key)
                    └─► S5  INTERNAL CACHE lookup  ◄ moved before external
                          ├─ hit ─────────────────────────────────────────────┐
                          └─ miss                                              │
                                └─► S6  External search (parallel, timeouts) ◄ │
                                      └─► dedupe (cheap key → StructureMatcher)│
                                            ├─ 1 polymorph ──────────────────►│
                                            ├─ >1 polymorphs ─► PICKER (or batch policy)
                                            └─ none
                                                  ├─ undoped ─► CrystaLLM: Z × SG × seeds,
                                                  │              relax all, rank by energy ◄
                                                  └─ doped ───► ONE doping engine (merge A+B) ◄
                                                                 host → family → site → charge
                                                                 → representation → ORDER ◄ → relax
                                      ▼
                          ONE validation gate (comp validity, min distance, SG sweep, E_hull) ◄
                                      ▼
                          export + provenance tier (A/B/C) + trace ◄ → write to cache
```

Why each change (details in `02_QUESTIONS_ANSWERED.md`):

1. **Cache first.** Your doc runs the 4 external calls, then checks internal. A cache hit should skip all network calls.
2. **One doping engine.** Two engines (`doping.py` and `dopant_pipeline.py`) is accumulated debt, not design.
3. **Order before relax.** MACE needs integer-occupancy atoms. Fractional occupancy cannot be relaxed or featurised.
4. **One validation gate** with standard metrics, not scattered checks.
5. **Provenance tier on every output** so users know whether they got an experimental structure or a guess.

---

## 3b. Techniques inside the flow (full list in file 07)

The flow above hides the doped and undoped internals. Every technique, in order:

**Doped path D1–D15:** host + dopant identification → family classification (spinel / perovskite / garnet / NASICON) → regime (inversion λ, Jahn–Teller) → candidate sites (CrystalNN, Wyckoff orbits) → site ranking (**Shannon radius mismatch + CFSE/OSPE**) → **charge compensation** → **fraction → supercell multiplier** → **supercell construction** → representation choice (**VCA** | **enumeration** | **SQS** | **Ewald Monte Carlo ordering**) → optional MLIP re-rank → relax (FIRE + cell filter, rattle) → **stoichiometry round-trip** → validation gate → **space-group sweep** → export + CIF re-read.

**Undoped path U1–U10:** prompt build (cell composition, Z, space group) → sampling (temperature, top-k) → parse → filter → MACE relax → NaN guard → space-group recompute → rank by energy → polymorph decision → validate + export.

Tested reference code for the doped-path techniques (VCA, supercell multiplier, enumeration, SQS, Ewald MC, charge compensation, round-trip, Shannon, CFSE, symmetry sweep, relax wrapper) is in `07_TECHNIQUES_PIPELINE_STEPS_AND_TESTED_CODE.md`.

---

## 4. Provenance tiers (what you can honestly promise)

You cannot "guarantee" a generated CIF. You can label how much evidence stands behind it.

| Tier | Meaning | Evidence |
|---|---|---|
| **A** | Experimental/DB structure returned verbatim | DB id, `StructureMatcher` agrees across ≥2 DBs |
| **B** | Generated or doped, relaxed, passes the gate | MACE converged, E_hull small, composition and charge valid, SG stable under tolerance sweep |
| **C** | Generated, any check weak or skipped | e.g. non-converged, disordered/unrelaxed, single sample only |

---

## 5. Defects and gaps in the current design (blunt list)

1. **Stage order.** Internal lookup after external. Wasteful and slower.
2. **Temperature escalation on bond failures** (`T = min(T+0.15, 1.5)`) **[DOC]**. Raising T increases randomness. It helps only if low-T sampling collapses to the same wrong structure; it does not fix bad bond lengths. Try varying cell composition (Z) and space-group conditioning instead. **[VERIFY by experiment]**
3. **`symprec=0.1`** is loose (pymatgen default 0.01). It can report *higher* symmetry than is real, merging small distortions that matter (Jahn–Teller, tilts). Report the SG at several tolerances.
4. **CrystaLLM reliability.** Reported match rates on benchmark sets are roughly coin-flip for MP-20 (see `04_*`). For complex doped oxides, a generated host is a weak foundation. Prefer DB parents.
5. **Training-set leakage.** CrystaLLM is trained on millions of CIFs from the same databases you search. Testing it on structures it saw proves memory, not generation. Test on held-out or post-cutoff structures.
6. **Disordered output breaks the next page.** VCA/fractional-occupancy CIFs cannot be featurised by CHGNet. `PropertyPredictionPage` will error or mis-evaluate. Gate the hand-off (E1101) or order first.
7. **Mixed levels of theory.** MACE-MP-0 energies vs the Materials Project PBE convex hull: they were trained on PBE data, so they are *roughly* consistent, but errors of tens of meV/atom are normal. Do not claim stability with a tight threshold.
8. **No `Z` strategy documented.** CrystaLLM prompts use a *cell composition* (formula × Z). Z is unknown a priori **[VERIFY in `generate.py`]**.
9. **Max-iteration constant not documented.** **[VERIFY]**
10. **Two doped engines, no stated reason** **[DOC silent]**.
11. **No automated regression tests / benchmark** in the docs. Without them, "accuracy" is unknown.
12. **Stale/hardcoded items elsewhere** (not CIF-specific): `SECRET_KEY`, CORS wildcard, temp file race. See backend doc §10.

---

## 6. Validation checklist — what to inspect at each point

| Where | Inspect | Tool |
|---|---|---|
| After Stage 0 | formula parses; elements real; charge plausibility (warn only) | `Composition(formula)`, `Composition.oxi_state_guesses()` |
| After Stage 1 | `is_doped`, rule that fired, host/dopant/site/fraction | log |
| After Stage 2 | canonical formula, trace | `Composition.reduced_formula` |
| After DB search | #hits per DB, duplicates, polymorph groups | `StructureMatcher`, `AflowPrototypeMatcher` |
| After generation | parse OK, min distance, charge balance, density, SG header vs actual | `Structure.is_valid()`, `smact`, `SpacegroupAnalyzer` |
| After relaxation | converged?, max force, energy finite, volume change %, SG sweep | ASE logs, spglib |
| After doping | composition drift, occupancy sums, charge, site correctness | `Composition`, custom |
| Before export | round-trip: write CIF → read → same composition/SG/lattice | `CifWriter`, `Structure.from_str` |
| Before hand-off | structure ordered; no partial occupancy | `structure.is_ordered` |
| Before featurising | species supported by model, cell size acceptable | feature code |

Standard "validity" checks used by generative-model papers (worth copying):
- **Structural validity:** minimum interatomic distance > 0.5 Å.
- **Compositional validity:** SMACT charge-neutrality + electronegativity check.
- **Space-group consistency:** declared SG equals the SG recomputed from the coordinates (CrystaLLM's own validity includes this).

---

## 7. Where to use which library

| Need | Library | Notes |
|---|---|---|
| Parse/write CIF | `pymatgen.io.cif.CifParser/CifWriter` | `CifWriter(s, symprec=0.01)` for a symmetrised CIF |
| Symmetry | `pymatgen.symmetry.analyzer.SpacegroupAnalyzer` (spglib) | run a `symprec` sweep |
| Structure comparison | `StructureMatcher` | defaults ltol 0.2, stol 0.3, angle 5° |
| Prototype/polymorph label | `pymatgen.analysis.prototypes.AflowPrototypeMatcher` | |
| Charge balance | `Composition.oxi_state_guesses`, `BVAnalyzer`, `smact` | intermetallics and mixed-valence give false negatives |
| Coordination | `CrystalNN` | |
| Ordering | `OrderDisorderedStructureTransformation` (Ewald), `EnumerateStructureTransformation` (needs enumlib), `icet` SQS, ATAT `mcsqs` | |
| Relaxation | ASE `FIRE` + `FrechetCellFilter`; MACE-MP-0 | `ExpCellFilter` is deprecated in newer ASE |
| XRD simulation | `pymatgen.analysis.diffraction.xrd.XRDCalculator` | |

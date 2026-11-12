# 06 — Prompts for a Coding Agent

How to use: paste **P0 (master context)** once at the start of the session, then paste **one task prompt at a time**. Do not hand the agent several tasks at once. Run the acceptance check before moving on.

Order that works: P1 → P2 → P3 → P4 (safe, small) → P5 → P6 → P7 → P8 → P9 → P10 (larger).

---

## P0 — Master context (paste first)

```
You are working in the IndianMatter repository (Windows path E:\IndianMatter).
Stack: FastAPI backend (backend/main.py, port 8000), React+Vite frontend (src/), 
CIF generator sub-app (cif_generator/webapp.py mounted at /cif) with pipeline code in 
cif_generator/cif_pipeline/. ML: MACE-MP-0 (relax.py), CrystaLLM (generate.py), pymatgen, matminer, ASE.

RULES
1. Before changing anything, READ the relevant files and summarise what they currently do in 5-10 lines.
   Never assume behaviour from file names. If something differs from my description, tell me.
2. Make the smallest change that satisfies the task. Do not refactor unrelated code.
3. Do not change public API response shapes unless the task says so; add fields, don't rename/remove.
4. Every change gets tests (pytest). Run them and show output. If you cannot run something (GPU, API key), 
   say so explicitly and write the test so it skips cleanly (pytest.mark.skipif).
5. Never invent numbers, accuracy figures, file paths or function names. If a name is unknown, grep for it.
6. No secrets in code. Read keys from environment variables.
7. After each task, output: (a) files changed, (b) what was verified, (c) what was NOT verified, (d) risks.
8. Keep Python >=3.10 compatible, type-hint new functions, add docstrings with one example.
9. If a task is ambiguous, ask ONE concise question before coding.

DELIVERABLE STYLE: short, factual, no marketing language.
```

---

## P1 — Step tracker and error codes

```
TASK: Add a per-step trace and error codes to the CIF pipeline.

CONTEXT: cif_generator/cif_pipeline/orchestrator.py run_pipeline() runs stages: recognition, classify,
normalize (matching.py), external search, internal search, generate/doping, filter, relax, export.
Today the response only has a final `source` field in PipelineResult (models.py).

DO
1. Create cif_generator/cif_pipeline/trace.py with:
   - dataclass StepRecord(step, status["ok"|"warn"|"fail"|"skipped"], ms, code, message, data)
   - class Trace with .steps list and .to_json()
   - class PipelineError(Exception) carrying .code (e.g. "E201") and .step
   - decorator/context-manager `traced("S2_recognition")` that times a stage, records ok/fail, re-raises PipelineError
2. Define the error-code table from 01_PIPELINE_WORKFLOW_AND_ERRORS.md section 2 as an Enum in trace.py.
3. Wire the trace through run_pipeline(): every stage appends a StepRecord. On failure the result keeps
   `source="failed"` AND includes the code and the step in which it failed.
4. Add `trace: list[dict]` to PipelineResult and to the /cif/api/generate JSON response (additive only).
5. Frontend: in src/pages/cif/CIFGenerationPage.tsx show the trace as a vertical stepper (step name, 
   ok/fail icon, ms, error message). Keep existing UI intact.

ACCEPTANCE
- pytest: empty formula -> trace shows S1 fail with E101; fictitious element -> S2 fail with E201;
  successful DB hit -> all steps ok, total ms > 0.
- Existing tests still pass. Response is backward compatible.
```

---

## P2 — Internal cache first, with versioned keys

```
TASK: Make the internal CIF cache run BEFORE external database search and make it safe.

CONTEXT: search_internal.py _query_internal_db() currently runs AFTER search_external_databases() 
(Stage 3 then Stage 4 in the docs). Backend already uses MongoDB (backend/database.py, db IndianMaterialsAI).

DO
1. READ search_internal.py and tell me what store it actually uses today.
2. Reorder in orchestrator.py: normalise -> internal cache lookup -> (miss) external search.
3. Implement cache layer:
   - L1: cachetools.TTLCache (size 512, ttl 1h)
   - L2: MongoDB collection `cif_cache` with unique index on `key`
   - key = sha256(canonical_formula + doping_spec_json + options_json + PIPELINE_VERSION 
           + crystallm_ckpt_hash + mace_model_name + seed_policy)
   - value = cif_string, space_group, energy_per_atom, source, tier, trace, created_at
4. Rules: never cache source=="failed"; cache is_reliable=False only with that flag stored; 
   a cache hit must set trace step "S5_cache" status ok with data {hit: true}.
5. Config: env CIF_CACHE=on|off, PIPELINE_VERSION constant in models.py.
6. Provide a CLI `python -m cif_pipeline.cache stats|purge`.

ACCEPTANCE
- Test: same request twice -> second call makes ZERO external API calls (mock them and assert not called).
- Test: bumping PIPELINE_VERSION invalidates old entries.
- Test: failed results are not stored.
```

---

## P3 — Optional LLM fallback in Stage 0 (validated, never trusted)

```
TASK: Add an optional LLM fallback to recognition.py for names/acronyms that deterministic rules cannot resolve.

CONSTRAINTS
- Off by default. Enabled only if env LLM_RECOGNITION=on and an API key env var is present.
- Called ONLY after all deterministic sub-steps fail (after _try_case_normalization).
- The LLM must return strict JSON: {"formula": str|null, "confidence": float, "reason": str}.
- Validate with pymatgen Composition(...). If it fails, return no result.
- Result is marked source="llm_suggested" and needs_confirmation=True; the pipeline must NOT continue 
  silently — return a response the UI can confirm (reuse the pattern of ambiguous_polymorphs).
- 5 s timeout, 1 retry max, cache by sha256(input). Never log API keys.
- Use the Anthropic Python SDK; model name from env LLM_MODEL.

DO
1. Create cif_pipeline/recognition_llm.py implementing llm_resolve(text) as in 02_QUESTIONS_ANSWERED.md C3.
2. Hook it into recognize_compound_formula().
3. Add endpoint support: /cif/api/parse-formula returns {llm_suggested: {...}} when used.
4. Tests with a fake client: valid JSON, invalid JSON, non-element formula, timeout, flag off.

ACCEPTANCE
- With flag off, behaviour is byte-for-byte the same as before (add a regression test).
- With flag on and hallucinated formula "Xx2O3", result is rejected.
```

---

## P4 — Validation gate module (standard metrics)

```
TASK: Create ONE validation function used by every path before export.

CREATE cif_pipeline/validate.py with:
  validate_structure(structure, *, target_composition=None, tol=0.03) -> ValidationReport
checks (each returns pass/fail/warn + numeric value):
  - is_ordered
  - min interatomic distance (> 0.5 A fail; > 0.7*sum covalent radii warn)
  - per-site occupancy sum <= 1
  - composition drift vs target_composition (relative, tol)
  - charge balance: Composition.oxi_state_guesses() and smact validity (warn-only for metals/intermetallics)
  - space group at symprec in (0.001, 0.01, 0.05, 0.1) and flag if it changes
  - volume per atom sanity (compare to sum of ionic/atomic volumes within factor 0.5-2.0)
  - CIF round trip: write with CifWriter, re-read, compare composition, nsites, SG

ValidationReport: dataclass with .passed (bool), .items list, .to_json(), .to_markdown().

INTEGRATE
- Replace scattered checks in filter_rules.py by calls to validate_structure but keep function names 
  (validate_doped_structure) as thin wrappers.
- Add the report to PipelineResult.diagnostics.

ACCEPTANCE
- tests/test_validate_seeded_defects.py: take 5 known-good CIFs (pymatgen test files or generated by 
  Structure.from_spacegroup), inject each defect from 04_TESTING_AND_VALIDATION.md section 4, 
  assert all are rejected and all originals pass.
```

---

## P5 — Disorder handling: order before relax, and gate the hand-off

```
TASK: Stop returning un-featurisable (disordered) CIFs silently.

CONTEXT: In doping.py disordered/fractional-occupancy structures skip MACE relaxation on purpose.
PropertyPredictionPage hands the CIF to /api/calculations/predict-properties, whose CHGNet feature 
extractor needs ordered atoms.

DO
1. READ doping.py, representation.py, ordering.py and report which representations exist today.
2. Add to PipelineResult: `is_ordered: bool`, `representation: "VCA"|"ordered"|"SQS"|"enumeration"`.
3. New option `ordered_output: bool = True` in the request. If True and result is disordered:
   build an ordered supercell using (in order): enumeration if <= 20000 raw configs, else SQS (icet) 
   if installed, else OrderDisorderedStructureTransformation (Ewald); then relax with MACE.
   Cap supercell atoms (default 200); if x_target cannot be met within cap, return x_real and 
   a warning E914 with both values.
4. Backend: in /api/calculations/predict-properties, if the parsed structure is not ordered, return 
   HTTP 422 with code E1101 and a message explaining how to order it. Do NOT crash.
5. Frontend: show a badge "VCA (average structure)" vs "Ordered (relaxed)" and disable the 
   "Predict properties" button for VCA outputs with a tooltip.

ACCEPTANCE
- Test: Li6.5La3Zr1.5Ta0.5O12 -> ordered output, composition within 3 % of target, relaxed (mock MACE if no GPU).
- Test: sending a partially-occupied CIF to predict-properties returns 422 E1101, not 500.
```

---

## P6 — Merge the two doping engines

```
TASK: Replace the two doped paths (doping.py "path A" and dopant_pipeline.py "path B") by one engine
WITHOUT breaking either endpoint.

STEP 1 (analysis only, no edits): Read doping.py and dopant_pipeline.py and produce a table: 
function-by-function overlap, inputs/outputs, differences in behaviour, which tests cover each. 
Show me the table and wait for my OK.

STEP 2 (after OK):
- Keep dopant_pipeline.py as the engine. Move resolve_parent_structure() (DB then CrystaLLM fallback) 
  into a shared module and call it from the engine.
- doping.apply_doping() becomes a thin adapter calling the engine; keep its signature.
- /cif/api/doped-cif and the orchestrator doped branch must produce identical results for identical inputs.
- Delete nothing until the characterisation tests below pass.

CHARACTERISATION TESTS FIRST: for 5 doped cases from 04_TESTING_AND_VALIDATION.md section 3, 
snapshot the current outputs of BOTH paths (composition, nsites, site assignment) before refactoring; 
after refactoring assert the unified engine reproduces them, or document each intended difference.

ACCEPTANCE: all snapshots match or each difference is listed and justified; flake8/ruff clean.
```

---

## P7 — Benchmark harness and report generator

```
TASK: Implement the benchmark described in 04_TESTING_AND_VALIDATION.md.

DO
1. Create tests/cases_100.csv (formula,family) exactly from section 2 of that file; mark polymorph-prone 
   compounds with a `polymorphs=true` column.
2. Create tests/cases_doped_20.csv from section 3 with columns: formula,host,dopant,site,expected_comp.
3. Implement tests/benchmark_cif_pipeline.py from the skeleton in section 5. Add the missing request flags:
   `disable_db_search` and `seed` to the request model and the orchestrator (additive, default off).
4. Implement ground truth fetching with the Materials Project API (env MP_API_KEY), cached on disk (JSON).
5. Implement scoring for T1-T9; write reports/raw_results.json and reports/validation_report.md using the 
   template in section 6. Aggregate by family; include per-code failure counts, latency p50/p95, 
   determinism table.
6. Add CLI flags: --families, --limit N, --seeds 0,1,2, --no-gpu, --resume.
7. Skip (not fail) tests needing GPU/API key; print how many were skipped.

DO NOT fabricate results. If run was partial, the report header must say so.

ACCEPTANCE: `python tests/benchmark_cif_pipeline.py --limit 5 --families rock_salt` runs end to end and 
produces both report files.
```

---

## P8 — Space-group sweep and symmetry reporting

```
TASK: Replace single-tolerance space-group reporting with a sweep.

DO
1. Add cif_pipeline/symmetry_utils.py: sg_sweep(structure, tols=(0.001,0.01,0.05,0.1)) -> dict, plus 
   `stable_sg(structure)` returning the SG that is constant over the widest tolerance range and a flag 
   `symmetry_ambiguous` if the SG changes across the sweep.
2. In export.py keep symprec=0.1 only for the written CIF's symmetry operations if I confirm; 
   otherwise default to 0.01. Ask me which before changing.
3. After relaxation in generate.py and doping.py, call sg_sweep and put the result in diagnostics.
4. In generate.py, when the selection of competing space groups happens, use stable_sg, not the loose one.
5. Add "rattle and re-relax once" as an option (env/CLI flag) to escape symmetry-locked saddles: 
   atoms.rattle(stdev=0.02, seed=...) then relax again; keep the lower-energy result.

ACCEPTANCE
- Test with a synthetic slightly-distorted cubic structure: symprec 0.01 -> lower symmetry, 0.1 -> cubic, 
  and symmetry_ambiguous == True.
```

---

## P9 — Local database mirror for fast lookup

```
TASK: Add an optional local mirror so common lookups do not need the network.

DO
1. Create scripts/build_local_mirror.py that downloads (using official APIs/dumps; respect licences 
   and rate limits) structures for: Materials Project (needs MP_API_KEY), JARVIS-DFT (public dump), 
   OQMD (public), COD (open). Store in SQLite: table structures(source, source_id, reduced_formula, 
   space_group, nsites, volume_per_atom, e_hull, is_experimental, cif_text), index on reduced_formula.
2. Add search_local.py with query(reduced_formula) -> list[Candidate].
3. In search_external.py: if env CIF_LOCAL_MIRROR=path is set, use the mirror first; only call remote 
   APIs when the mirror has no hit or is older than N days.
4. Add scripts/benchmark_latency.py that times: each remote API, local mirror, all-parallel remote. 
   Output a table with p50/p95.
5. Do NOT commit the data. Add the DB path to .gitignore. Document sizes and licences found.

ACCEPTANCE
- With the mirror on, a formula present in the mirror triggers zero HTTP calls (mocked) and returns 
  the same candidates (after dedupe) as the remote path in a recorded fixture.
```

---

## P10 — Polymorph picker and batch policy

```
TASK: Make polymorph disambiguation informative and usable in batch mode.

DO
1. For each candidate return: source, source_id, space_group (symbol+number), AFLOW prototype label 
   (pymatgen AflowPrototypeMatcher, best effort), volume/atom, e_hull (if known), 
   is_experimental, nsites, density.
2. Add `default_choice_reason` ("experimental, lowest e_hull") and mark one candidate default, 
   but still return source="ambiguous_polymorphs" in web mode.
3. Add request field `polymorph_policy: "ask"|"lowest_ehull"|"experimental_first"` (default "ask"). 
   Batch mode must pass an explicit policy; the chosen policy is stored in the output.
4. Frontend: a modal listing candidates in a table with the default highlighted; the user must click Confirm.
5. Tests: TiO2 returns rutile+anatase+brookite candidates in a recorded fixture; policy experimental_first 
   picks rutile in batch mode; "ask" never auto-picks.

ACCEPTANCE: no code path auto-selects a polymorph when policy == "ask".
```

---

## P11 — CrystaLLM sampling policy experiment (don't assume, measure)

```
TASK: Test whether raising temperature on bond failures actually helps. Do not change production defaults yet.

CONTEXT: generate.py escalates T = min(T+0.15, 1.5) when bond failures dominate. I suspect lowering T or 
changing the cell composition Z / space-group conditioning is better.

DO
1. Read generate.py and report: how the prompt is built, how Z is chosen, the max-iteration constant, 
   and the loop condition. Quote the lines.
2. Write experiments/sampling_policy.py comparing policies on 30 compounds (from cases_100.csv, DB search disabled):
   A: current escalation   B: fixed T=1.0   C: fixed T=0.8   D: vary Z in {1,2,4,8} at T=1.0 
   E: condition on candidate space groups.
   Metrics per policy: valid-sample rate, converged rate, match_loose rate vs truth, time per success.
3. Save results as CSV + a short markdown summary with the numbers and the recommended default.
4. Only after I approve, change the default.

ACCEPTANCE: reproducible with fixed seeds; the summary states sample sizes and does not overclaim.
```

---

## P12 — Documentation sync

```
TASK: Update the architecture docs so they match the code after tasks P1-P11.

DO
- Update the CIF section of the architecture guide: new stage order (cache before external), trace, 
  error codes, validation module, merged doping engine, provenance tiers.
- Regenerate the file tree with one-line comments per file.
- List remaining known gaps honestly.
Do not describe anything you did not verify by reading the code or running a test.
```

---

## Prompt-writing tips used above (so you can write your own)

1. **Ask for reading first**, so the agent reports reality, not assumptions.
2. **One task per prompt**, small diff, explicit acceptance test.
3. **Additive API changes only**; never silent renames.
4. **"Do not fabricate"** lines for numbers and names.
5. **Analysis-then-approval** for risky refactors (P6, P8, P11).
6. **Make the agent state what it did NOT verify.**


---

## P13 — Integrate the tested doping toolkit

```
TASK: Integrate the reference implementations from 07_TECHNIQUES_PIPELINE_STEPS_AND_TESTED_CODE.md into the
CIF pipeline without changing behaviour that already works.

STEP 1 (analysis only): Read doping.py, dopant_pipeline.py, fractions.py, representation.py, ordering.py, mlip.py.
For each of these techniques say whether it already exists and where: fraction->supercell multiplier, supercell 
construction, VCA, enumeration, SQS, Ewald Monte Carlo ordering, MLIP re-rank, stoichiometry round-trip, 
charge compensation, Shannon mismatch, CFSE/OSPE, space-group sweep. Produce a table: technique | exists? | file:function | 
differences from doping_toolkit.py. Wait for my OK.

STEP 2 (after OK): For techniques that are MISSING, add them from doping_toolkit.py into the right module 
(do not create a duplicate parallel module). For techniques that EXIST, keep yours and add a test comparing it to the 
toolkit on the MgO + 25 % Ni case; report any disagreement.

CONSTRAINTS
- Keep icet optional (import inside the function; raise a clear error if missing; fall back to Ewald MC).
- Keep enumlib optional; the pure-Python enumerator is limited to raw <= 20000 configs.
- Do not claim multi-sublattice SQS support (the toolkit mixes one sublattice only).
- Add unit tests from the test outputs in file 07 (fraction table, enumeration counts 1 and 2 unique for 
  n=1 and n=2 in the 4-site MgO cell, charge-compensation numbers 0.5 and 0.1, CFSE/OSPE values).

ACCEPTANCE: new tests pass; existing doped-path tests unchanged; the report lists what is still missing 
(family.py, regime.py, spinel_build.py, general_doping.py behaviours are NOT in the toolkit).
```

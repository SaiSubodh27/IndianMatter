# PIPELINE MAP — one folder, one picture

`cif_files\` is now the **single ordered master folder** for the whole CIF
generation pipeline. Every stage folder contains:

- `_README.txt` — what this stage does, where errors land
- `_CODE.md` — which `cif_generator/cif_pipeline/*.py` module implements it
- artifacts (CIFs, reports) as the pipeline runs

The Python code physically stays in `cif_generator\cif_pipeline\` (moving it
would break every import); this folder is its ordered mirror + output home.

```
00_raw_input ──► 01_stage0_recognition ──► 02_stage1_classification
──► 03_stage2_normalization ──► 04_stage3_external_db ──► 05_stage4_internal_db
──► 06_generated_candidates ──► 07_filtered_valid ──► 08_relaxed
──► 09_final_cif ──► (10_errors side-bin, 11_reports side-bin)
──► 12_property_prediction (post-CIF)
```

---

## Where everything from the Figma plan lives in the code

| Concept from the presentation | Implemented in | Stage folder | Status |
|---|---|---|---|
| Compound recognition (rules) | `recognition.py` (10 strategies) | 01 | ✅ 100/100 audited |
| LLM second-level checker | `recognition.py::_llm_resolve_formula` (Groq, `.env`) | 01 | ✅ live-tested |
| Doped/undoped classification | `classify.py` | 02 | ✅ 100/100 |
| Shannon radii | `site_preference.py::get_shannon_radius` + `SHANNON_RADII` table (also consumed by `general_doping.py`, `intent.py`) | 06 | ✅ |
| CFSE / OSPE (octa vs tetra site) | `site_preference.py` — `CFSE_OCTAHEDRAL_PREFERENCE` table (d⁴–d¹⁰, per element+oxidation state) | 06 | ✅ |
| VCA | `representation.py` chooser + `spinel_build.py::build_spinel(mode="vca")` — fractional-occupancy CIF for XRD/Rietveld | 06 | ✅ |
| SQS / ordered / enumerate / ensemble | `representation.py` (`build_sqs` with Warren-Cowley SRO scoring, `build_enumerate`) | 06 | ✅ |
| **Ewald energy simulation** | `ordering.py` — Ewald summation with formal charges + Monte Carlo site-ordering surrogate (σ charge spreading, O(N²) loop documented); ALSO `spinel_build.py` ranks ordered supercells by `EwaldSummation` energy | 06 + 07 | ✅ as **pre-filter surrogate only** (audit rule: unscreened Ewald overstates real differences — final energies come from MACE, not Ewald) |
| Polymorph handling | `matching.py::disambiguate_polymorphs` + `search_external.py` returns ALL matches (MP gives e.g. 26 for Fe2O3) | 03/04 | ✅ ask-user or most-stable default |
| MACE model loading | `relax.py` (`mace_mp(model/device from .env)`) | 08 | ✅ code wired; runs on CPU/GPU |
| CrystaLLM model loading | `generate.py` — needs `CRYSTALLM_CHECKPOINT_PATH` in `.env` | 06 | ⚠️ wired, checkpoint not configured |
| MLIP routing / VCA guard | `mlip.py` (refuses fractional-occupancy relaxation) | 08 | ✅ |
| Validation gates | `filter_rules.py`, `geometry.py`, `validation.py`, `mesp_check.py` | 07 | ✅ |
| Supercells & symmetry | `supercell.py`, `symmetry_matrix.py`, `symmetry_paths.py` | 06 | ✅ |
| Property prediction (ML) | `property_prediction_models/` — feature extractor incl. CFSE-estimate, ionic-radius features, E_hull tool, MACE adapter | 12 | ✅ separate tree, post-CIF |
| Training/research | `offline_training_and_research/` | 12 | ✅ separate tree |

---

## What is covered vs not covered

### ✅ Covered and validated
- Stages 0/1/2 — **100/100** measured (`11_reports/validation_results.md`)
- Site preference physics: Shannon + CFSE + charge reasoning
- All doping representations: VCA, ordered (Ewald-ranked), SQS, enumerate, ensemble
- Validation gates (bonds, dedupe, charge, representation-aware checks)
- MACE relaxation with post-relax space-group re-derivation
- Polymorph disambiguation (never guessed silently)
- External DBs: MP (**key live, verified**), OQMD, JARVIS, COD
- Property prediction model tree (Stage 12)

### ⚠️ Wired but pending configuration
- ~~CrystaLLM — needs `CRYSTALLM_CHECKPOINT_PATH`~~ → **✅ configured & live-tested 2026-11-11** (`11_reports/online_validation.md`)
- Live end-to-end proof → **✅ done** (MP fetch, MACE relax, doped path, generation loop — see `11_reports/online_validation.md`)

### ❌ Not covered (deliberate / backlog)
- **Internal DB (Stage 05)** — deferred per your request (stub returns [])
- Parallel external-DB search — sequential today; ThreadPoolExecutor fix documented in `QA_ANSWERS.md` Q6
- Ewald as a **final** energy — used only as surrogate pre-filter; true final energies need DFT (out of scope)
- XRD/Rietveld comparison of generated vs reference CIF — `reference_fetch.py` fetches references, comparison tooling not built
- AFLOW source — route stub exists in `backend/routes/`, not wired into Stage 04

---

## P3–P12 sweep (see cif_files/11_reports/p3_p12_status.md for the full table)
- P3 LLM fallback → `recognition_llm.py` (strict JSON, `LLM_RECOGNITION=on`, never silent — stops at S2 with `llm_needs_confirmation`)
- P4 validation gate → `validate.py` (distance/occupancy/drift/charge/SG/volume/roundtrip) → `PipelineResult.validation_report`
- P5 disorder → `is_ordered`/`representation` fields, VCA→ordered via Ewald enum (200-atom cap), backend 422 E1101, frontend badge
- P6 → STEP 1 analysis only (`11_reports/p6_doping_engine_analysis.md`) — **awaiting OK to merge engines**
- P7 benchmark → `scripts/benchmark_cif_pipeline.py`, reports in `11_reports/benchmark/` (100/100 offline)
- P8 SG sweep → `symmetry_utils.py` (`sg_sweep`/`stable_sg`), doped final SG uses it
- P9 local mirror → `scripts/build_local_mirror.py` + `search_local.py` + `CIF_LOCAL_MIRROR` fast path in `search_external.py`
- P10 polymorph policy → `_pick_by_policy` (`ask`|`lowest_ehull`|`experimental_first`), enriched candidate cards
- P11 sampling experiment → `experiments/sampling_policy.py` (script only, not run)
- Tests: `tests/` 23 passed

---

## Regenerate the per-stage code maps
```powershell
python scripts\build_code_maps.py
```

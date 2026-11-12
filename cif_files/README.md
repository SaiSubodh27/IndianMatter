# CIF FILES — Master Manifest (pipeline sequence, error map, status)

> 📌 **Start with `PIPELINE_MAP.md`** — the one-page map of where every
> concept (Ewald, CFSE, Shannon, VCA/SQS, polymorphs, model loading) is
> implemented, and what is covered vs not. Each stage folder now also carries
> a `_CODE.md` linking it to the exact `cif_generator/cif_pipeline/` modules.

This folder is the physical home for every CIF artifact the pipeline touches,
organised **in the exact order the pipeline runs**. Each numbered folder has a
`_README.txt` saying what belongs there. Nothing is ever silently deleted —
failed artifacts go to `10_errors/` so you can always trace what happened.

## The sequence (what runs, in what order, which file does it)

| Order | Stage | Code | Folder | What happens |
|---|---|---|---|---|
| 0 | Raw input | webapp / API POST | `00_raw_input/` | Whatever the user typed (formula, sentence, acronym, mineral name) |
| 1 | **Stage 0 Recognition** | `cif_pipeline/recognition.py` | `01_stage0_recognition/` | Turns raw text into a clean chemical formula. 7 strategies in order: molecular mapping → abbreviation (LSMO/YBCO…) → all-caps case fix → mineral names → direct parse → cleaned parse (Unicode subscripts, hydrates, `(s)` states) → `1-x / x=` algebraic → sentence extraction → case reconstruction → ask user |
| 2 | **Stage 1 Classification** | `cif_pipeline/classify.py` | `02_stage1_classification/` | Doped vs undoped: hint → doping phrase → algebraic `A(1-x)B(x)` → fractional-coefficient shape → ask user. Builds `DopingSpec` (host, site, dopant, fraction, co-dopants) |
| 3 | **Stage 2 Normalization** | `cif_pipeline/matching.py` | `03_stage2_normalization/` | Undoped → reduced formula (`Fe4O6`→`Fe2O3`). Doped → NEVER reduced; matched by occupancy ratio ±3%. Produces `NormalizationTrace` shown in UI |
| 4 | **Stage 3 External DB search** | `cif_pipeline/search_external.py` | `04_stage3_external_db/` | Materials Project, OQMD, JARVIS, COD. Returns ALL hits (polymorphs kept, never collapsed) |
| 5 | **Stage 4 Internal DB search** | `cif_pipeline/search_internal.py` | `05_stage4_internal_db/` | Your own stored CIFs, same matching rules as Stage 3 |
| 6 | **Stage 5a Generation** | `cif_pipeline/generate.py` | `06_generated_candidates/` | Only if not found anywhere. CrystaLLM feedback loop: generate 25 → filter → relax → diagnose → adjust temperature → retry, up to 5 iterations |
| 7 | **Stage 5b Filtering** | `cif_pipeline/filter_rules.py` | `07_filtered_valid/` | Compound-type-aware bond lengths, symmetry, charge balance, duplicate removal |
| 8 | **Stage 6 Relaxation** | `cif_pipeline/relax.py` | `08_relaxed/` | MACE-MP-0 + ASE FIRE, fmax = 0.05 eV/Å, max 200 steps; space group re-determined AFTER relaxation (spglib, symprec 0.1) |
| 9 | **Stage 7 Final CIF** | `orchestrator.py` | `09_final_cif/` | The deliverable CIF + provenance (source, record id, URL, energies, SG) |
| — | Errors | all stages | `10_errors/` | Parse failures, filter rejections, relax NaN, ambiguous polymorphs |
| — | Reports | audit scripts | `11_reports/` | Accuracy CSV/MD, timing stats (see `accuracy_audit_offline.*`) |

## Where errors come from, and how each stage handles them

| Stage | Typical error | Handling in code |
|---|---|---|
| 0 | "NACL" parses as fake N/Ac/L compound | `_fictitious_elements()` type-identity guard rejects placeholder species |
| 0 | "co2" → cobalt dimer | `EXPLICIT_MOLECULAR_MAPPINGS` forces CO2 |
| 0 | Unresolvable text | `ask_user` fallback; otherwise `source="failed"` with full warning trail |
| 1 | "Undoped X" regex trap ("Un" as dopant) | case-sensitive regex + `Element("Un")` validation closes the hole |
| 1 | fraction=0.0 / ≥1.0 boundaries | treated as undoped / flagged as full substitution |
| 2 | formula not parseable | raw input used as-is, reason recorded in trace |
| 3 | one DB hangs/crashes | socket default timeout 20 s; MP wrapped in 90 s daemon-thread deadline; OQMD 2 retries; COD capped at 6 CIF fetches; failing source returns [] and never kills the pipeline |
| 3 | multiple polymorphs | `disambiguate_polymorphs`: requested SG checked first; else stability-sorted picker; non-interactive default = most stable (lowest energy_above_hull), full list always kept |
| 4 | internal DB not yet wired | `_query_internal_db` is a documented stub returning [] |
| 5 | CrystaLLM checkpoint missing | explicit RuntimeError naming the env var (`CRYSTALLM_CHECKPOINT_PATH`) |
| 5 | all candidates fail filters | dominant-failure diagnosis raises temperature +0.15 (cap 1.5) and retries |
| 6 | NaN/inf forces | optimizer-divergence guard preserves initial geometry, converged=False |
| 6 | disordered occupancies | MACE relaxation skipped (ASE needs ordered atoms); geometry + SG preserved, flagged |
| 6 | non-convergence after 200 steps | max force reported; result flagged not-reliable, never silently accepted |

## "Which step are we at" — status template

Every `PipelineResult` already carries the trail (`recognition_result`,
`normalization_trace`, `diagnostics_history`, `doped_validation`,
`relaxation_status`, `final_space_group`). Drop this JSON next to any CIF to
make the folder self-describing:

```json
{
  "compound": "La0.7Sr0.3MnO3",
  "current_step": "stage6_relaxation",
  "stage0_recognition": {"method": "abbreviation", "resolved": "La0.7Sr0.3MnO3"},
  "stage1_classification": {"is_doped": true, "host": "LaMnO3", "dopant": "Sr", "fraction": 0.3},
  "stage2_normalization": {"search_key": "La0.7Sr0.3MnO3", "rule": "doped - never reduced"},
  "stage3_external_db": {"queried": ["MP", "OQMD", "JARVIS", "COD"], "hits": 0},
  "errors": [],
  "is_reliable": true
}
```

## Current status (as of this audit)

| Stage | Status | Proof |
|---|---|---|
| 0 Recognition | ✅ 100/100 (100%) — extraction-order bug fixed | `11_reports/validation_results.md` |
| 1 Classification | ✅ 100/100 | same |
| 2 Normalization | ✅ 100/100 | same |
| 3 External DBs | ✅ implemented (sequential today) | needs API key to re-run live |
| 4 Internal DB | ⏸ deferred (per request) | stub returns [] |
| 5a Generation | ✅ checkpoint configured; live-tested | `generate.py` + `11_reports/online_validation.md` |
| 5b Filtering | ✅ implemented + type-aware | `filter_rules.py` |
| 6 Relaxation | ✅ MACE-MP-0 wired | `relax.py` |

**Bug fixed (2026-11-11):** input `"La0.7Sr0.3MnO3 perovskite"` was recognised
as CaTiO3 — the mineral-name sliding window matched the word "perovskite"
before the embedded formula got extracted. **Fix applied in
`recognition.py`:** formula extraction now runs BEFORE the common-name window.
Audit result after the fix: **100/100 across Stages 0, 1 and 2** —
see `11_reports/validation_results.md` (before → after table included).

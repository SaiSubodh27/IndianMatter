# CIF generation pipeline — validation

Independent validation of the CIF generation pipeline against Materials Project
(MP) and Crystallography Open Database (COD) references, per
`CIF_Pipeline_Validation_Agent_Brief.md`.

## Layout

```
cif_validation/
├── env.json                     # frozen environment (git sha, packages, health)
├── config/                      # case tables + settings (thresholds, seeds, API)
├── 01_pipeline_outputs/         # pipeline runs (modes A–F) — NOT in git
├── 02_reference_mp/             # MP references per case — NOT in git (cache + CIFs)
├── 03_reference_cod/            # COD references per case — NOT in git (cache + CIFs)
├── 04_comparisons/              # metrics per case (small JSON tables)
├── 05_reports/                  # validation_report.md, summary tables, plots
└── 06_logs/                     # raw logs + retry log — NOT in git
```

## Rerun order

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
Set-Location E:\IndianMatter

# 0. environment freeze (server must be up: `python webapp.py` from cif_generator/)
& $py scripts\validation\00_build_case_tables.py     # (only if case tables change)
& $py scripts\validation\write_env_json.py

# 0b. flag + library tests (must pass before any run)
& $py scripts\validation\tests\test_compare_lib.py
& $py scripts\validation\tests\flag_plumbing_test.py
& $py scripts\validation\tests\flag_seed_test.py
& $py scripts\validation\tests\flag_nconfigs_test.py
& $py scripts\validation\tests\flag_representation_test.py
& $py scripts\validation\tests\http_smoke_test.py
& $py scripts\validation\tests\test_report_math.py

# 1. references (MP + COD, cached on disk)
& $py scripts\validation\01_fetch_references.py

# 2. pipeline runs (modes A–F; --limit/--families/--resume/--no-gpu supported)
& $py scripts\validation\02_run_pipeline.py --mode A
& $py scripts\validation\02_run_pipeline.py --mode B
& $py scripts\validation\02_run_pipeline.py --mode C
& $py scripts\validation\02_run_pipeline.py --mode C2
& $py scripts\validation\02_run_pipeline.py --mode D
& $py scripts\validation\02_run_pipeline.py --mode E
& $py scripts\validation\02_run_pipeline.py --mode F

# 3. comparisons (compare_lib.py verbatim)
& $py scripts\validation\03_compare.py

# 4. report (PART I)
& $py scripts\validation\04_make_report.py
```

## Request flags added for the validation (each its own commit)

| flag | commit | applies to |
|---|---|---|
| `disable_db_search` | `2743e8b6` | `POST /api/generate` (GenerationRequest) |
| `seed` | `4d320a98` | `POST /api/generate`, `POST /api/doped-cif` |
| `n_configs` | `61ac24ce` | `POST /api/generate` (GenerationRequest) |
| `representation` | `c65bce42` | `POST /api/generate`, `POST /api/doped-cif` |

`polymorph_policy` already existed on `GenerationRequest` (verified, not changed).

Pipeline code is otherwise frozen: every run records the git sha from
`env.json`, and nothing was edited to make a case pass. Failures are data.

## Notes

- API server: `python webapp.py` in `cif_generator/` → `http://127.0.0.1:8000`.
- GPU is unavailable in this environment; all runs use MACE on CPU
  (`--no-gpu` is a no-op here).
- Reference data is cached under `02_reference_mp/_cache/` and
  `03_reference_cod/_cache/`; MP ≤ 20 req/s, COD 1.1 s between requests.
- COD is queried per spaced Hill formula (`Cl Na`, `Ce O2`); formulas that
  return nothing are retried as an element-set query (`el1..el8` sorted
  symbols). HTTPS is tried first, plain HTTP is a logged fallback.
- COD CIFs that pymatgen rejects at the default `occupancy_tolerance` because a
  solid solution is stored as two full-occupancy species on one site are retried
  at `occupancy_tolerance=2.0`; the tolerance used is recorded per entry.
- Oxidation-state decorations in COD CIFs are stripped before any comparison
  (otherwise `StructureMatcher` is asymmetric).
- Ordered polymorphs are clustered with `StructureMatcher` on primitive,
  plain-element cells; disordered ones by space group + volume/atom within 5 %
  (approximation, recorded in `reference_polymorphs.json`).
- MP reference sets for polymorph-rich compounds are capped at the 150
  lowest-E_hull entries (recorded in the case notes) so clustering stays
  tractable.

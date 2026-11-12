"""Builds per-stage _CODE.md files inside cif_files/, so every stage folder
carries its own map of which cif_generator/cif_pipeline modules implement it.
Run again any time the module mapping changes."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "cif_files"

MAP = {
    "00_raw_input": """\
# Stage 00 — Raw input · CODE MAP
| Code (cif_generator/) | Role |
|---|---|
| `webapp.py` | FastAPI entrypoint — receives typed text / CIF upload (`GenerationRequest`), plus request fields `ordered_output` (P5) and `polymorph_policy` (P10) |
| `frontend/`, `backend/routes/` | UI + REST routes feeding the pipeline |
| `cif_pipeline/user_interaction.py` | ask-user callback plumbing (ambiguity prompts) |
| `cif_pipeline/batch_processor.py` | batch testing / multi-input processing engine on top of the pipeline |
| `cif_pipeline/config.py` | centralized .env loading (MP key, CrystaLLM checkpoint, LLM/MACE settings) — read once, no module touches dotenv directly |
| `cif_pipeline/cache.py` | P2 result cache (L1 TTLCache + L2 Mongo `cif_cache`); CLI `python -m cif_pipeline.cache stats|purge` |
""",
    "01_stage0_recognition": """\
# Stage 01 — Recognition · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `recognition.py` | 10 ordered strategies: mapping → abbreviation → all-caps → direct → cleaned → x-notation → sentence extraction → common names → **LLM fallback (strategy #9, P3)** → ask user. Every answer gated by `_try_parse` (real elements only) |
| `recognition_llm.py` | P3 strict-JSON LLM fallback: `LLM_RECOGNITION=on` flag, sha256 cache, 5 s timeout / 1 retry, hallucinated-element rejection; result labelled `llm_suggested` + `needs_confirmation=True` (orchestrator stops at S2 — never silent) |
| `main.py` | CLI entry calling `recognize_compound_formula` |
""",
    "02_stage1_classification": """\
# Stage 02 — Classification · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `classify.py` | doped vs undoped; host / dopant / fraction extraction |
| `family.py` | compound family (oxide spinel, perovskite, fluorite…) → bond tolerances |
| `regime.py` | spinel cation distribution decision: normal / inverse / distorted / mixed + inversion λ (D3 regime step) |
| `intent.py` | user intent parsing (technique, site preference, structure type) |
| `fractions.py` | stoichiometry fraction math |
""",
    "03_stage2_normalization": """\
# Stage 03 — Normalization · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `matching.py` | `normalize_formula_for_search`, `doped_formulas_match` (±3% occupancy), `disambiguate_polymorphs` |
| `fractions.py` | reduced-formula math (`Fe4O6` → `Fe2O3`) |
""",
    "04_stage3_external_db": """\
# Stage 04 — External DB search · CODE MAP
| Code | Role |
|---|---|
| `cif_pipeline/search_external.py` | MP / OQMD / JARVIS / COD queries; returns ALL matches for polymorph handling (sequential today — parallel fix documented in QA Q6). **P9:** consults the local SQLite mirror first when `CIF_LOCAL_MIRROR` is set — zero HTTP on a hit |
| `scripts/build_local_mirror.py`, `scripts/search_local.py` | P9 mirror builder (MP+COD+JARVIS → SQLite, polite delays) + query helper |
| `mp_cache/` (repo root) | persistent MP response cache — repeat lookups are local |
| `cif_pipeline/reference_fetch.py` | fetches a reference CIF for later XRD-style comparison |
""",
    "05_stage4_internal_db": """\
# Stage 05 — Internal DB · CODE MAP (STUB — deferred per request)
| Code | Role |
|---|---|
| `cif_pipeline/search_internal.py` | `_query_internal_db` returns [] until wired |
| `backend/database.py` | the user DB it will connect to |
| `scripts/populate_all_databases_mongodb.py`, `scripts/link_material_ids.py` | bulk population tooling |
""",
    "06_generated_candidates": """\
# Stage 06 — Candidate generation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `generate.py` | CrystaLLM loop (needs `CRYSTALLM_CHECKPOINT_PATH`); P11 additive knobs `temperature`/`top_p`/`top_k` (top_p unsupported by the sampler — recorded, not faked) |
| `representation.py` | **technique chooser** — VCA / ordered / SQS / enumerate / ensemble; `build_sqs`, `build_enumerate` (Warren-Cowley SRO scoring) |
| `doping_toolkit.py` | **tested reference implementations** of every doped-path technique: fraction→multiplier, VCA, symmetry-deduplicated enumeration, Ewald MC ordering, SQS glue, Shannon/CFSE/OSPE/JT helpers, relax wrapper (`tests/test_doping_toolkit.py` — 14 passed; SQS skipped: icet absent) |
| `spinel_build.py` | spinel A/B site plan builder; VCA mode (fractional occupancy) vs ordered supercell ranked by **Ewald energy** |
| `doping.py`, `general_doping.py`, `dopant_pipeline.py` | dopant application paths (P6 merge analysis: `11_reports/p6_doping_engine_analysis.md`) |
| `site_preference.py` | **Shannon radii + CFSE/OSPE** octahedral-vs-tetrahedral site decisions (used before building) |
| `supercell.py`, `symmetry_matrix.py`, `symmetry_paths.py` | cell expansion + symmetry ops |
| `parents.py` | parent-structure handling |
""",
    "07_filtered_valid": """\
# Stage 07 — Filtering / validation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `filter_rules.py` | type-aware bond checks, `StructureMatcher` de-duplication |
| `validate.py` | **P4 single validation gate** — PBC-aware min distance (0.5 Å hard fail), occupancy sums, composition drift ≤3 %, charge balance (warn-only for metals), SG sweep, volume/atom, CIF round-trip → `PipelineResult.validation_report`; wired via `orchestrator._validate_final` |
| `geometry.py` | lattice / distance geometry checks |
| `validation.py` | representation-aware validation (VCA = ensemble average, never snapshot-checked) |
| `mesp_check.py` | formal charge / charge-balance plausibility |
| `ordering.py` | **Ewald-sum Monte Carlo** site-ordering surrogate (formal charges; pre-filter only, never a final energy) |
| `site_analysis.py` | post-build site verification |
""",
    "08_relaxed": """\
# Stage 08 — Relaxation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `relax.py` | **MACE** (`mace_mp`, model/device from `.env`) — FIRE/OptimizeBFGS-style minimization, fmax ≤ 0.05 eV/Å, NaN guards, **space group re-derived AFTER relaxation** |
| `symmetry_utils.py` | **P8 SG sweep** — `sg_sweep` (SG at each symprec) + `stable_sg` (longest-run SG, ambiguity flag); doped final SG comes from this |
| `mlip.py` | MLIP routing; refuses VCA (fractional occupancy can't be relaxed as force-field snapshot) |
| `orchestrator.py` | P5 ordering step: disordered doped output → `OrderDisorderedStructureTransformation` (200-atom cap; E914 warn on failure/cap) BEFORE relaxation |
""",
    "09_final_cif": """\
# Stage 09 — Final CIF · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `formatting.py` | final CIF writer with provenance comments (source, method, energies, reliability flag) |
| `spinel_cif.py` | spinel-specific CIF writer |
| `orchestrator.py` | result fields `is_ordered` / `representation` / `validation_report` / `default_choice_reason` (P4/P5/P10); frontend badge reads them |
""",
    "10_errors": """\
# Stage 10 — Errors / trace · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `trace.py` | **P1**: `StepRecord` / `Trace` / `PipelineError` / `ErrorCode` enum (E101–E1101 per docs/01 error table) — every stage timed + coded |
| `orchestrator.py` | builds the trace for S1–S10; generation failure code derived from diagnostics (E903 vs E901) |
| `models.py` | `PipelineResult` (+ `trace`, `is_ordered`, `representation`, `validation_report`, `default_choice_reason`), failure states (`ambiguous_polymorphs`, `failed`, `llm_needs_confirmation`…) |
| `provenance.py` | full audit trail (method, source URL, energies) |
""",
    "11_reports": """\
# Stage 11 — Reports · CODE MAP
Files: `validation_results.md`, `comparison.md`, `online_validation.md`, `accuracy_audit_offline.{csv,md}` (regenerate: `python scripts/cif_accuracy_audit.py`), `benchmark/{raw_results.csv,validation_report.md}` (regenerate: `python scripts/benchmark_cif_pipeline.py`), `p6_doping_engine_analysis.md`, `p3_p12_status.md`, `doping_toolkit_validation.md`.
Tests backing these numbers: `tests/` (38 passed, 1 skipped).
""",
    "12_property_prediction": """\
# Stage 12 — Property prediction · CODE MAP (post-CIF, separate module tree)
| Code (property_prediction_models/) | Role |
|---|---|
| `models/mace_adapter.py` | MACE wrapper for property single-points |
| `Surrogative_models/feature_extractor.py` | descriptor engine incl. **CFSE estimate, spin-state probability, Shannon ionic-radius mean/std, polymorphic tendency** features |
| `prediction/EHull_Prediction_Tool/ehull_tool.py` | E_hull stability ranking with `StructureMatcher` |
| `offline_training_and_research/` | model training notebooks/scripts |
""",
}

for folder, body in MAP.items():
    d = ROOT / folder
    d.mkdir(exist_ok=True)
    (d / "_CODE.md").write_text(body, encoding="utf-8")
    print("wrote", str(d / "_CODE.md"))

# ---- coverage check: every cif_pipeline module must be mentioned somewhere ----
pipeline_dir = ROOT.parent / "cif_generator" / "cif_pipeline"
mentioned = "\n".join(MAP.values()).lower()
missing = [
    p.name for p in sorted(pipeline_dir.glob("*.py"))
    if p.stem != "__init__" and p.name.lower() not in mentioned
]
if missing:
    print("\nUNMENTIONED MODULES in cif_files/_CODE.md maps:")
    for m in missing:
        print("  -", m)
    raise SystemExit(1)
print("\ncoverage OK: every cif_pipeline module is mentioned in a _CODE.md map")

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
| `webapp.py` | FastAPI entrypoint — receives typed text / CIF upload (`GenerationRequest`) |
| `frontend/`, `backend/routes/` | UI + REST routes feeding the pipeline |
| `cif_pipeline/user_interaction.py` | ask-user callback plumbing (ambiguity prompts) |
""",
    "01_stage0_recognition": """\
# Stage 01 — Recognition · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `recognition.py` | 10 ordered strategies: mapping → abbreviation → all-caps → direct → cleaned → x-notation → sentence extraction → common names → **Groq LLM fallback** → ask user. Every answer gated by `_try_parse` (real elements only) |
| `main.py` | CLI entry calling `recognize_compound_formula` |
""",
    "02_stage1_classification": """\
# Stage 02 — Classification · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `classify.py` | doped vs undoped; host / dopant / fraction extraction |
| `family.py` | compound family (oxide spinel, perovskite, fluorite…) → bond tolerances |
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
| `cif_pipeline/search_external.py` | MP / OQMD / JARVIS / COD queries; returns ALL matches for polymorph handling (sequential today — parallel fix documented in QA Q6) |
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
| `generate.py` | CrystaLLM loop (needs `CRYSTALLM_CHECKPOINT_PATH`) |
| `representation.py` | **technique chooser** — VCA / ordered / SQS / enumerate / ensemble; `build_sqs`, `build_enumerate` (Warren-Cowley SRO scoring) |
| `spinel_build.py` | spinel A/B site plan builder; VCA mode (fractional occupancy) vs ordered supercell ranked by **Ewald energy** |
| `doping.py`, `general_doping.py`, `dopant_pipeline.py` | dopant application paths |
| `site_preference.py` | **Shannon radii + CFSE/OSPE** octahedral-vs-tetrahedral site decisions (used before building) |
| `supercell.py`, `symmetry_matrix.py`, `symmetry_paths.py` | cell expansion + symmetry ops |
| `parents.py` | parent-structure handling |
""",
    "07_filtered_valid": """\
# Stage 07 — Filtering / validation · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `filter_rules.py` | type-aware bond checks, `StructureMatcher` de-duplication |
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
| `mlip.py` | MLIP routing; refuses VCA (fractional occupancy can't be relaxed as force-field snapshot) |
""",
    "09_final_cif": """\
# Stage 09 — Final CIF · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `formatting.py` | final CIF writer with provenance comments (source, method, energies, reliability flag) |
| `spinel_cif.py` | spinel-specific CIF writer |
""",
    "10_errors": """\
# Stage 10 — Errors / trace · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `models.py` | `PipelineTrace`, stage failure states (`ambiguous_polymorphs`, `failed`…) |
| `provenance.py` | full audit trail (method, source URL, energies) |
""",
    "11_reports": """\
# Stage 11 — Reports · CODE MAP
`validation_results.md`, `comparison.md`, `accuracy_audit_offline.{csv,md}` (regenerate: `python scripts/cif_accuracy_audit.py`), `QA_ANSWERS.md`.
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

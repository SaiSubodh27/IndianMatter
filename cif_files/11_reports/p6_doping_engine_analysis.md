# P6 STEP 1 — Doping-engine overlap analysis (ANALYSIS ONLY — no code changed yet)

**Status: awaiting user OK before STEP 2 (merge).** Per the P-series rules, a
risky refactor gets an analysis table first. Nothing in `doping.py` or
`dopant_pipeline.py` was modified when this document was produced.

## What each engine does today

| | `doping.py` (path A, 376 lines) | `dopant_pipeline.py` (path B, 1312 lines) |
|---|---|---|
| Called by | `orchestrator.run_pipeline` doped route (`apply_doping_with_validation`) | webapp `/api/doped-cif` + `generate_cif_from_formula` (formula-driven, standalone) |
| Input | parent structure (resolved first) + `DopingSpec` | `DopantRequest` OR raw formula string; finds its own parent (`_find_db_parent`) |
| Site choice | `_find_candidate_sites` + `_recommend_site_for_dopant` (+ `site_preference.py`) | `_preferred_site` / `_preferred_isovalent_site` (regex+charge heuristics) |
| Charge logic | `_check_charge_compensation` (warn-level) | `_assess_charge` + `_compensation_options` + `_mixed_valence_split` (richer: compensation modes, mixed valence, oxidation assignment) |
| Validation | `apply_doping_with_validation` → `DopedValidation` (occupancy, notes) | `_snap_spec_to_budget`, `_roundtrip_ok`, `_rounding_severity`, `Check` list |
| Output | `(structure, DopedValidation)` tuple | `DopedCifResult` (cif text, tagged modes, provenance, warnings) |
| Uniqueness | — | `_cif_with_tag` (deterministic tagging/seed) |

## Overlap table (function-level)

| Concern | doping.py | dopant_pipeline.py | Same semantics? |
|---|---|---|---|
| Parent structure source | `resolve_parent_structure` (MP search / generation) | `_find_db_parent` (offline stubs only) | **NO** — A resolves live, B is offline-only |
| Candidate-site discovery | `_find_candidate_sites` | `_preferred_site` | NO — different heuristics |
| Substitution math | inline in `apply_doping` | `_apply_substitution` / `_snap_spec_to_budget` | similar intent, different rounding (A tolerance-based, B budget-snapping) |
| Charge handling | `_check_charge_compensation` (warn) | `_assess_charge` + `_compensation_options` | NO — B much richer |
| Validation & report | `DopedValidation` | `Check` + `_roundtrip_ok` | overlapping intent, different dataclasses |
| Final CIF emission | orchestrator `structure_to_cif` | `_cif_with_tag` | B adds deterministic tags/seed |

## Real consumers (why blind merging is risky)

- `orchestrator.py` imports `apply_doping_with_validation` (path A) — used by the main pipeline AND the validated live run (La₀.₇Sr₀.₃MnO₃ → Sr1.2La2.8Mn4O12 Pnma).
- `webapp.py` route `/api/doped-cif` uses `generate_cif_from_formula` / `generate_doped_cif` (path B) — the UI doped form.
- Live-validation evidence exists for BOTH paths separately; a merge would invalidate the recorded run provenance for one of them.

## Recommended STEP 2 (pending your OK)

**Extract shared core, keep both facades (option B — lowest risk):**

1. Move charge logic into one module `doping_core.py`: port `dopant_pipeline._assess_charge`, `_compensation_options`, `_mixed_valence_split` as the canonical implementation; make `doping._check_charge_compensation` a thin wrapper (warn-level callers unchanged).
2. Move site recommendation into `doping_core.py`: canonical = path A's `site_preference.py`-backed chooser; path B's regex heuristic becomes fallback when site_preference is inconclusive.
3. Keep BOTH entry points (`apply_doping_with_validation`, `generate_doped_cif`) — zero signature changes; all API changes additive.
4. Tests: existing end-to-end doped run (La₀.₇Sr₀.₃MnO₃) must reproduce identical output structure + provenance before/after the refactor (golden test).

**Alternative (option A — true merge into one engine)** touches webapp routes and risks regressing the UI doped form; not recommended without a dedicated testing window.

**Nothing was executed for STEP 2. This document only analyzes.**

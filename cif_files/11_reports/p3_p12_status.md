# P3–P12 Status (this session's sweep)

All tasks implemented in one pass; each section states what WAS and WAS NOT verified.

| Task | Deliverables | Tests | Verified |
|---|---|---|---|
| **P3** LLM fallback | `cif_pipeline/recognition_llm.py` (strict-JSON contract, sha256 cache, 5 s timeout / 1 retry, `LLM_RECOGNITION=on` flag); `recognition.py` strategy #9 rewired (`method="llm_suggested"`, `needs_confirmation=True`); orchestrator stops at S2 with `source="llm_needs_confirmation"` + trace warn E203; `models.RecognitionResult.needs_confirmation` | 5 unit tests (flag-off regression, hallucinated-element rejection, malformed JSON, valid JSON, default-off) | ✅ offline. **NOT verified against live Groq** in this sweep (earlier live LLM tests exist for the pre-P3 variant) |
| **P4** validation gate | `cif_pipeline/validate.py` — min interatomic distance (PBC-aware, 0.5 Å hard fail), occupancy sums, composition drift (≤3 %), charge balance (warn-only for metals), SG sweep, volume/atom sanity (molar-volume reference), CIF round-trip; wired into orchestrator (`_validate_final`) for DB-match + doped-relaxed paths → `PipelineResult.validation_report` | 4 tests: good passes, overlap fails, drift fails, disordered warns | ✅ |
| **P5** disorder gating | `PipelineResult.is_ordered` / `representation` on all exits; doped path orders VCA output via `OrderDisorderedStructureTransformation` (200-atom cap, E914 warn on failure/cap); backend `/api/predict-properties` → HTTP 422 E1101 for disordered CIFs; frontend representation badge (VCA / Ordered) | covered indirectly (disordered warn + ordering import); **422 route NOT browser-tested** | ⚠️ partial |
| **P6** doping engines | **STEP 1 ONLY**: `cif_files/11_reports/p6_doping_engine_analysis.md` — overlap table + consumers + recommended option B (shared `doping_core.py`, keep both facades) | n/a | **STEP 2 awaiting your OK** (per rules) |
| **P7** benchmark | `scripts/benchmark_cif_pipeline.py` (+ `--limit/--families/--online`); reports → `cif_files/11_reports/benchmark/{raw_results.csv,validation_report.md}` | **Full run executed**: 100/100 Stage 0, 100/100 Stage 1, 100/100 Stage 2, determinism 100/100, p50/p95 = 0.0/0.2 ms (offline stages only) | ✅ offline; T1–T9 full matrix NOT run |
| **P8** SG sweep | `cif_pipeline/symmetry_utils.py` (`sg_sweep`, `stable_sg` — longest-run selection, ambiguity flag); doped final SG now from `stable_sg`; trace `S10_symmetry` warn when sweep disagrees | 2 tests: rocksalt stable Fm-3m, strained → ambiguous | ✅ |
| **P9** local mirror | `scripts/build_local_mirror.py` (MP+COD+JARVIS→SQLite, polite delays), `scripts/search_local.py`; `search_external` consults mirror first when `CIF_LOCAL_MIRROR` set (zero HTTP on hit) | scripts import-clean; **no data downloaded** (mirror DB starts empty; fetches need MP key + network) | ⚠️ code only |
| **P10** polymorph policy | `orchestrator._pick_by_policy` + `polymorph_policy` param (`ask` never auto-picks; `lowest_ehull`, `experimental_first`); `GenerationRequest.polymorph_policy`; candidate enrichment in webapp (nsites, density, volume/atom, e_hull, AFLOW prototype — best-effort) | 3 policy unit tests | ✅ offline; AFLOW matcher NOT exercised live |
| **P11** sampling experiment | `experiments/sampling_policy.py`; additive knobs on `generate_with_feedback_loop` (`temperature`/`top_p`/`top_k` — top_p recorded as **not applied**, nanoGPT sampler lacks it) | **NOT executed** (full run is hours on CPU) — script + smoke option only | ⚠️ script only |
| **P12** docs sync | this file; `PIPELINE_MAP.md` code maps regenerated; P6 analysis doc | n/a | ✅ |

## Test totals
`tests/` — **23 passed** (P1: 4, P2: 5, this sweep: 14) in 28.5 s.

## Known limitations (stated, not hidden)
- P3 live-LLM path untested this session; `LLM_RECOGNITION` is **off by default** — set `LLM_RECOGNITION=on` in `.env` to enable.
- P5's 422 hand-off and frontend badge not browser-tested.
- P9 mirror never populated (empty DB → remote search unchanged).
- P11 experiment not run; CPU budget is the blocker (same reason Sr₃Bi₂O₆ convergence stays unproven).
- P6 STEP 2 requires your approval (analysis doc has the recommendation).

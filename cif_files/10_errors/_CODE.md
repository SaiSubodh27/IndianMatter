# Stage 10 — Errors / trace · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `trace.py` | **P1**: `StepRecord` / `Trace` / `PipelineError` / `ErrorCode` enum (E101–E1101 per docs/01 error table) — every stage timed + coded |
| `orchestrator.py` | builds the trace for S1–S10; generation failure code derived from diagnostics (E903 vs E901) |
| `models.py` | `PipelineResult` (+ `trace`, `is_ordered`, `representation`, `validation_report`, `default_choice_reason`), failure states (`ambiguous_polymorphs`, `failed`, `llm_needs_confirmation`…) |
| `provenance.py` | full audit trail (method, source URL, energies) |

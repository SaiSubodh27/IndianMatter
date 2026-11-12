# 11_reports
Validation, audit, benchmark and analysis outputs for the CIF pipeline.

Contents:
- accuracy_audit_offline.csv/.md — 100-case offline Stage 0/1/2 audit (100/100)
- validation_results.md, comparison.md, online_validation.md — stage + live validation matrix
- benchmark/ — P7 harness output (raw_results.csv, validation_report.md; 100/100 offline)
- p6_doping_engine_analysis.md — P6 STEP 1 analysis (merge awaits user OK)
- p3_p12_status.md — what was done/verified per P-series task

Regenerate: python scripts\build_code_maps.py (maps), python scripts\benchmark_cif_pipeline.py (benchmark).
See ..\README.md for the full pipeline map, error handling and current status.

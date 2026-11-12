# Stage 09 — Final CIF · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `formatting.py` | final CIF writer with provenance comments (source, method, energies, reliability flag) |
| `spinel_cif.py` | spinel-specific CIF writer |
| `orchestrator.py` | result fields `is_ordered` / `representation` / `validation_report` / `default_choice_reason` (P4/P5/P10); frontend badge reads them |

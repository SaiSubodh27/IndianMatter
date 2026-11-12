# Stage 12 — Property prediction · CODE MAP (post-CIF, separate module tree)
| Code (property_prediction_models/) | Role |
|---|---|
| `models/mace_adapter.py` | MACE wrapper for property single-points |
| `Surrogative_models/feature_extractor.py` | descriptor engine incl. **CFSE estimate, spin-state probability, Shannon ionic-radius mean/std, polymorphic tendency** features |
| `prediction/EHull_Prediction_Tool/ehull_tool.py` | E_hull stability ranking with `StructureMatcher` |
| `offline_training_and_research/` | model training notebooks/scripts |

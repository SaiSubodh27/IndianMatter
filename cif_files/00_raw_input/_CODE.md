# Stage 00 — Raw input · CODE MAP
| Code (cif_generator/) | Role |
|---|---|
| `webapp.py` | FastAPI entrypoint — receives typed text / CIF upload (`GenerationRequest`) |
| `frontend/`, `backend/routes/` | UI + REST routes feeding the pipeline |
| `cif_pipeline/user_interaction.py` | ask-user callback plumbing (ambiguity prompts) |

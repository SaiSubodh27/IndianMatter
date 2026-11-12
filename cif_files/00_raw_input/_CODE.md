# Stage 00 — Raw input · CODE MAP
| Code (cif_generator/) | Role |
|---|---|
| `webapp.py` | FastAPI entrypoint — receives typed text / CIF upload (`GenerationRequest`), plus request fields `ordered_output` (P5) and `polymorph_policy` (P10) |
| `frontend/`, `backend/routes/` | UI + REST routes feeding the pipeline |
| `cif_pipeline/user_interaction.py` | ask-user callback plumbing (ambiguity prompts) |
| `cif_pipeline/batch_processor.py` | batch testing / multi-input processing engine on top of the pipeline |
| `cif_pipeline/config.py` | centralized .env loading (MP key, CrystaLLM checkpoint, LLM/MACE settings) — read once, no module touches dotenv directly |
| `cif_pipeline/cache.py` | P2 result cache (L1 TTLCache + L2 Mongo `cif_cache`); CLI `python -m cif_pipeline.cache stats|purge` |

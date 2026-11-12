# Stage 04 — External DB search · CODE MAP
| Code | Role |
|---|---|
| `cif_pipeline/search_external.py` | MP / OQMD / JARVIS / COD queries; returns ALL matches for polymorph handling (sequential today — parallel fix documented in QA Q6). **P9:** consults the local SQLite mirror first when `CIF_LOCAL_MIRROR` is set — zero HTTP on a hit |
| `scripts/build_local_mirror.py`, `scripts/search_local.py` | P9 mirror builder (MP+COD+JARVIS → SQLite, polite delays) + query helper |
| `mp_cache/` (repo root) | persistent MP response cache — repeat lookups are local |
| `cif_pipeline/reference_fetch.py` | fetches a reference CIF for later XRD-style comparison |

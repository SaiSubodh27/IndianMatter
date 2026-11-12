# Comparisons — CIF Sources, Generators, and Our Pipeline

Companion to `validation_results.md` and `../QA_ANSWERS.md`.

---

## 1. CIF source comparison (where structures come from)

| Source | Type | Access | Strengths | Watch-outs | Used at |
|---|---|---|---|---|---|
| **ICSD** | Experimental XRD | Subscription | Gold standard measured structures | Paywalled; licence restrictions on redistribution | — (not wired) |
| **COD** | Experimental XRD | Free / open | ~500k entries, public domain, per-entry CIF downloads | Some entries flagged theoretical; text search needs formula verification | Stage 3 (`_query_cod`) |
| **Materials Project** | DFT-relaxed | Free API key | ~150k structures + formation energy + E_hull (stability ranking) | DFT cell ≈ 1–2% off experiment; needs `MP_API_KEY` | Stage 3 (`_query_materials_project`) |
| **OQMD** | DFT | Free REST | ~1M entries, formation energies | Filter is "contains", needs client-side exact check | Stage 3 (`_query_oqmd`) |
| **JARVIS-DFT** | DFT (OptB88vdW) | Free download | ~75k entries, rich properties | First load = 1.5 GB download | Stage 3 (`_query_jarvis`) |
| **AFLOW** | DFT | Free API | ~3M entries | Not wired yet (route stub exists in `backend/routes/aflow.py`) | — |
| **CrystaLLM (generated)** | Generative LLM | Local checkpoint | Can produce compounds *not in any database* | Raw output must be filtered + relaxed — never trusted as-is | Stage 5a (`generate.py`) |

## 2. Generative-model comparison (if you ever swap the generator)

| Model | Method | Space-group control | Notes |
|---|---|---|---|
| **CrystaLLM** (ours) | Autoregressive LLM over CIF text | Yes — prompt-conditioned | Deterministic pipeline integration; token-level control of T / top_k |
| MatterGen | Diffusion on labelled graphs | Yes | SOTA for property-guided generation; heavier infra |
| CDVAE | VAE + diffusion | Partial | Older baseline |
| DiffCSP | Diffusion in SG space | Yes | Strong SG constraints, less chemistry control |

Our interface (`_call_crystallm`) is generator-agnostic in spirit: any model
that returns CIF text can feed `filter_candidates → batch_relax → SG re-check`.

## 3. Our pipeline vs the alternatives — accuracy comparison

| Pipeline | Input handling | Composition guarantee | Geometry guarantee | Provenance |
|---|---|---|---|---|
| **Ours** | 100% recognition on a 100-case audit (acronyms, minerals, sentences, case fixes, algebraic x-notation) | Fictitious-element guard + occupancy-sum check + ±3% doped matching | Compound-type-aware bond filters + MACE relaxation to 0.05 eV/Å + NaN guards + post-relax SG re-derivation | Full trail: method, trace, source URL, energies, reliability flag |
| Naive "download from MP" | none | trusted | DFT-relaxed (good) but only covers known compounds | MP id only |
| Naive "LLM writes CIF" | none | none — hallucinations pass silently | none | none |

**Measured (offline audit, 100 compounds):**

| Metric | Ours |
|---|---|
| Stage 0 recognition | **100%** (was 99% before the extraction-order fix) |
| Stage 1 doped/undoped + spec | **100%** |
| Stage 2 normalization | **100%** |
| Per-case latency | < 5 ms |

## 4. Timing comparison (Stage 3 lookup per compound)

| Mode | Time | Notes |
|---|---|---|
| Live APIs, sequential (current code) | ~3–15 s | MP 1–3 s, OQMD 1–2 s, COD 2–6 s, JARVIS O(1) after load |
| Live APIs, 4-thread parallel (10-line change, in QA_ANSWERS.md Q6) | ≈ slowest source (~1–6 s) | recommended |
| In-house downloaded databases | **< 10 ms** | network latency eliminated; `mp_cache/` already caches MP responses |
| JARVIS first-ever load | + minutes (one-time 1.5 GB) | cached afterwards by jarvis-tools |

Compute stages (GPU vs CPU):

| Stage | CPU | GPU |
|---|---|---|
| CrystaLLM sampling (25 candidates) | tens of seconds | seconds |
| MACE relaxation (per structure, 200 steps) | ~10–60 s | ~1–10 s |

## 5. Validation gates our CIFs pass that raw downloads/LLM output don't

1. Formula can't contain fictitious elements (type-identity guard, hash-safe).
2. Doped compositions never silently reduced; occupancy sums ≈ 1.0.
3. Bond lengths checked against compound-type tolerances (oxide/sulfide/halide…).
4. Charge balance plausibility (skipped for intermetallics by design).
5. MACE relaxation to fmax ≤ 0.05 eV/Å or explicitly flagged "not reliable".
6. Space group re-derived **after** relaxation (never trust pre-relax labels).
7. Ambiguity (polymorphs, sites, co-dopants) surfaced to the user, never guessed.
8. Every artifact kept: candidates → `06_generated_candidates/`, failures → `10_errors/`.

---

*Raw per-case data: `accuracy_audit_offline.csv` · regenerate anytime with
`python scripts/cif_accuracy_audit.py`.*

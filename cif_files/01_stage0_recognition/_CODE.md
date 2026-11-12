# Stage 01 — Recognition · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `recognition.py` | 10 ordered strategies: mapping → abbreviation → all-caps → direct → cleaned → x-notation → sentence extraction → common names → **LLM fallback (strategy #9, P3)** → ask user. Every answer gated by `_try_parse` (real elements only) |
| `recognition_llm.py` | P3 strict-JSON LLM fallback: `LLM_RECOGNITION=on` flag, sha256 cache, 5 s timeout / 1 retry, hallucinated-element rejection; result labelled `llm_suggested` + `needs_confirmation=True` (orchestrator stops at S2 — never silent) |
| `main.py` | CLI entry calling `recognize_compound_formula` |

# Stage 01 — Recognition · CODE MAP
| Code (cif_pipeline/) | Role |
|---|---|
| `recognition.py` | 10 ordered strategies: mapping → abbreviation → all-caps → direct → cleaned → x-notation → sentence extraction → common names → **Groq LLM fallback** → ask user. Every answer gated by `_try_parse` (real elements only) |
| `main.py` | CLI entry calling `recognize_compound_formula` |

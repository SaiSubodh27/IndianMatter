# The Definitive CIF Workflow — Your 9 Steps → Exact Code

This is the canonical flow. Every step names the file/function responsible and
the check that guards it. Nothing here is aspirational — it is what runs today.

```
┌─────────────────────────────────────────────────────────────────────────┐
│ USER INPUT (typed text, acronym, mineral, sentence, doped formula)      │
└─────────────────────────────────────────────────────────────────────────┘
   │
   ▼
STEP 1+2  RECOGNITION  ── recognition.py (10 strategies, in order)
   • mapping → abbreviation → all-caps → direct → cleaned → x-notation
     → sentence extraction → common/mineral names → LLM fallback → ask user
   • mineral/abbreviation tables + conversational sentence parsing live here
   • LLM fallback = recognition_llm.py (P3): OFF unless LLM_RECOGNITION=on;
     strict-JSON Groq/OpenAI call; answer labelled llm_suggested +
     needs_confirmation=True → orchestrator STOPS (source="llm_needs_confirmation"),
     user confirms in the UI. Never silent.
   │
   ▼
STEP 3  PSEUDO-ELEMENT / SANITY GATE  ── recognition.py: _try_parse()
   • every candidate must parse with pymatgen AND contain only REAL elements
     (pymatgen silently accepts fictitious "Xx" as DummyElements — we check
     against the real element table; "Xx2O3" is rejected)
   • anything unparseable after all strategies → ask_user or fail (E2xx codes)
   │
   ▼
STEP 4  CLASSIFY + SEARCH
   ├─ classify.py (Stage 1): doped vs undoped, multi-level reliability order;
   │    extracts host / dopant / fraction / site; asks user ONLY if ambiguous
   ├─ cache.py (P2) FIRST: L1 in-process TTLCache + L2 Mongo cif_cache,
   │    sha256 version-bound keys, failures never cached → instant repeat answers
   ├─ search_external.py (Stage 4) when not cached. Search HIERARCHY:
   │    1. P9 local mirror (SQLite, zero HTTP) if CIF_LOCAL_MIRROR is set
   │    2. Materials Project (official API, MP_API_KEY, responses cached in mp_cache\)
   │    3. OQMD (public REST, no key)
   │    4. JARVIS-DFT (public dump, no key)
   │    5. COD (public REST, experimental; some entries is_theoretical)
   │  NORMALIZATION BEFORE SEARCH: matching.py normalize_formula_for_search()
   │    → canonical key so Fe4O6 and Fe2O3 hit the same records.
   │  DOPED MATCHING: doped_formulas_match() accepts ±3 % occupancy tolerance
   │    (La0.7Sr0.3MnO3 matches a La0.68Sr0.32MnO3 entry).
   │  Every hit keeps source/record_id/URL → provenance.py.
   │
   ▼
STEP 5  POLYMORPHS (same formula, many structures)
   • matching.py disambiguate_polymorphs(): dedupe across sources with
     StructureMatcher, then NEVER silently narrow:
       - web/interactive → all candidates surface to the UI picker (E701 warn)
       - batch policy (P10) → orchestrator._pick_by_policy:
           "ask" (default)      → never auto-picks
           "lowest_ehull"       → picks min energy-above-hull (reason recorded)
           "experimental_first" → skips theoretical entries, then lowest e_hull
       - default_choice_reason travels on the result so the choice is auditable
   • found CIFs are is_reliable=True, tagged "EXPERIMENTAL (database entry)"
   │
   ▼
STEP 6  UNDOPED / NOT-IN-DB → GENERATION  ── generate.py
   • builder prompt = cell composition (formula × Z) + optional space group;
     CrystaLLM (local checkpoint, CRYSTALLM_CHECKPOINT_PATH) samples N candidates
   • parse each sample; rejects counted (E901)
   • filter_rules.py: bond-length/type checks + StructureMatcher dedupe
   • relax survivors with MACE (STEP 7/8 below); NaN/inf guard = E902
   • recompute space group AFTER relaxation (spglib; never trust the
     pre-relax label) → symmetry_utils.py sg_sweep/stable_sg (P8):
     SG is only "real" if it survives the tolerance sweep
   • rank by energy/atom; >1 distinct SG inside the energy window →
     surface to the user (E701/E703) instead of silently picking
   │
   ▼
STEP 7  DOPED COMPONENT  ── doping.py (engine A) / dopant_pipeline.py (engine B)
   • parent resolution first (existing DB CIF or generated host)
   • site preference: site_preference.py — Shannon radius mismatch,
     CFSE/OSPE (octahedral vs tetrahedral), Jahn–Teller flag, inversion λ (regime.py)
   • charge compensation: _check_charge_compensation (A) / _assess_charge +
     _compensation_options + _mixed_valence_split (B) — aliovalent doping
     removes/adds mobile ions (Ta⁵⁺→Zr⁴⁺ in LLZO ⇒ 0.5 Li vacancy per Ta)
   • fraction → supercell: fractions.py resolve_neat_fraction (0.25 → 4 sites)
     + supercell.py (Hermite normal form, near-cubic)
   • representation choice (representation.py / spinel_build.py):
       VCA            → fractional-occupancy average  → see STEP 8 note
       ordered cell   → Ewald Monte Carlo ordering (ordering.py, pre-filter;
                        spinel_build.py ranks by Ewald for spinels)
       enumeration    → all distinct orderings (≤20 000 raw)
       SQS            → needs icet (optional import, clear error, MC fallback)
       MLIP re-rank   → mlip.py MACE single-points on the top few
   │
   ▼
STEP 8  VALIDATE → HAND OFF TO MODELS
   • validate.py (P4 gate, every path): PBC min distance (0.5 Å hard fail),
     occupancy ≤1, composition drift ≤3 %, charge balance (warn-only for
     metals), SG sweep, volume/atom sanity, CIF round-trip →
     PipelineResult.validation_report (+ E1001 warn on trace)
   • VCA / disordered outputs:
       - MACE relaxation is SKIPPED (force fields need integer atoms) —
         geometry preserved, SG still reported, relaxation_skipped=True
       - if ordered_output=True (default): orchestrator ORDERS the disordered
         output via Ewald enumeration BEFORE relax (200-atom cap → E914 warn)
       - property prediction (CHGNet): backend /api/predict-properties
         returns HTTP 422 E1101 for disordered CIFs — fail fast with an
         actionable message, never a 500
   • everything a model consumes is integer-occupancy + gate-passed
   │
   ▼
STEP 9  EXPORT
   • formatting.py writes the CIF with provenance comments (source, method,
     energies, is_reliable); trace.py stamps every stage's time + error code
```

**Where the API enters:** `cif_generator\webapp.py` (mounted at `/cif`) —
`/api/generate` runs `orchestrator.run_pipeline` with `ordered_output` (P5) and
`polymorph_policy` (P10) from the request body; the response carries the CIF,
`trace`, `validation_report`, `is_ordered`/`representation`, candidate cards
(nsites/density/e_hull/prototype). The property-model hand-off is
`backend/api/calculator_router.py /api/predict-properties`.

**Error codes at a glance:** E101/102 request · E201–204 recognition · E301
classify · E401 normalize · E601–603 external · E701/E703 ambiguous ·
E901–904 generation · E911–915 doped · E1001 validation · E1101 disordered
hand-off. Full table: `docs/docset/01_PIPELINE_WORKFLOW_AND_ERRORS.md`.

**Model-input guarantee (the point of it all):** any CIF this pipeline emits is
either (a) an experimental DB structure, or (b) generated → filtered → MACE-relaxed
→ gate-passed → integer-occupancy — i.e. directly consumable by MACE, CHGNet and
any DFT code as-is.

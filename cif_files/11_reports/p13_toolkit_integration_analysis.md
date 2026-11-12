# P13 STEP 1 — Toolkit-vs-pipeline technique table (ANALYSIS ONLY — no behaviour changed)

Per `06_CODING_AGENT_PROMPTS.md` P13. Sources read: `doping.py`, `dopant_pipeline.py`,
`fractions.py`, `representation.py`, `ordering.py`, `mlip.py`, `symmetry_utils.py`,
`validate.py`, `doping_toolkit.py`.

| Technique | Exists in pipeline? | Where (file : function) | Differences vs `doping_toolkit.py` |
|---|---|---|---|
| fraction → supercell multiplier | ✅ YES | `fractions.py : resolve_neat_fraction` (with near-cubic scaling, Hermite search via `supercell.py`) | pipeline version is richer (near-cubic cells, FractionPlan); toolkit's is the minimal tested reference |
| supercell construction | ✅ YES | `supercell.py` (Hermite normal form), `dopant_pipeline.py : _snap_spec_to_budget` | pipeline is production-grade; toolkit `[m,1,1]` simple diagonal (documented limit) |
| VCA | ✅ YES | `representation.py` (technique chooser), `dopant_pipeline.py` (fractional site specs) | pipeline emits fractional-occupancy sites; toolkit `make_vca` is the oxidation-state-aware reference (the oxi-state no-op bug was found+fixed there) |
| enumeration | ✅ YES | `representation.py : build_enumerate` | pipeline version is production; toolkit adds the pure-Python raw≤20000 guard + StructureMatcher dedupe values (C(4,2)=6→2 unique, verified) |
| SQS | ✅ YES (code present, **unverified — icet missing on this PC**) | `representation.py : build_sqs` (Warren-Cowley SRO scoring) | pipeline scores SRO; toolkit calls icet `generate_sqs` directly. Both single-sublattice only (constraint honoured) |
| Ewald Monte Carlo ordering | ✅ YES | `ordering.py : ClusterExpansion / order_doped_supercell` (`_ewald_energy`, `_random_sigma`) | pipeline uses cluster expansion + Coulomb pair energies; toolkit is direct pymatgen `EwaldSummation` Metropolis. Both are pre-filters, never final energies |
| MLIP re-rank | ✅ YES | `mlip.py : make_mace_energy_fn / try_make_energy_fn` | same idea; MACE availability is runtime-dependent on this PC |
| stoichiometry round-trip | ✅ YES | `dopant_pipeline.py : _roundtrip_ok` (+ `_rounding_severity`) | pipeline adds severity grading; toolkit `roundtrip_ok` is the ≤3 % pass/fail reference |
| charge compensation | ✅ YES | `doping.py : _check_charge_compensation`, `dopant_pipeline.py : _assess_charge + _compensation_options + _mixed_valence_split` | pipeline much richer (compensation modes, mixed valence); toolkit is arithmetic-only reference |
| Shannon mismatch | ✅ YES | `site_preference.py` (knowledge base) | toolkit `shannon_mismatch` = tested minimal version (Ta/Zr −11.1 %, Al/Zr −25.7 % verified) |
| CFSE/OSPE | ✅ YES | `site_preference.py`, features also in `property_prediction_models\Surrogative_models\feature_extractor.py` | toolkit `cfse_ospe` = tested minimal version (values verified) |
| space-group sweep | ✅ YES | `symmetry_utils.py : sg_sweep / stable_sg` (P8, wired into orchestrator + validate.py) | identical tolerances (0.001–0.1); toolkit returns dict only, pipeline adds longest-run stability + ambiguity flag |

## Verdict

**Nothing is missing** — every P13 technique exists somewhere in the pipeline, and the
toolkit (integrated last commit) serves as the tested reference + regression oracle.
STEP 2 therefore reduces to what is ALREADY DONE: toolkit added under
`cif_pipeline\doping_toolkit.py`, unit tests from file 07's outputs added
(fraction table, enum counts, charge-comp 0.5/0.1, CFSE/OSPE) in
`tests\test_doping_toolkit.py` — 14 passed, 1 skipped (SQS: icet absent, import inside
function, clear error — constraint honoured). icet optional ✅, enumlib optional ✅,
no multi-sublattice SQS claim ✅.

**Still NOT in the toolkit (as P13's acceptance requires stating):** family routing,
regime λ prediction, spinel_build 8a/16d/32e construction, general_doping's 11-stage
engine, Wyckoff-orbit enumeration — those remain pipeline-only behaviours
(`family.py`, `regime.py`, `spinel_build.py`, `general_doping.py`).

## No code change needed for P13 — awaiting OK only if you want production paths
rewritten to call the toolkit (recommended NO: production paths are richer; toolkit
stays as the test oracle).

---

# Clarity on the two zips (what they are, where they belong)

- **`files (3).zip`** = the complete 7-document set from the external review agent:
  `00_README_INDEX`, `01_PIPELINE_WORKFLOW_AND_ERRORS`, `02_QUESTIONS_ANSWERED`,
  `03_TECHNIQUES_EXPLAINED`, `04_TESTING_AND_VALIDATION`, `05_XRD_TO_CIF`,
  `06_CODING_AGENT_PROMPTS` (P0–P13).
- **`files (2).zip`** = a 4-doc subset of the same set (00, 01, 06, 07-techniques) —
  `07` is the file you pasted earlier that produced `doping_toolkit.py`.

They were sitting loose in `cif_files\` (which should hold only the mirror + reports).
They belong with the project documentation — extracted to `docs\docset\`, and removed
from `cif_files\` to keep that folder clean. `01` duplicates the copy already in
`docs\` — the docset copy is kept as the review-agent original.

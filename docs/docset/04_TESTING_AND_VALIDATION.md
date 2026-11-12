# 04 — Testing, Validation Report, Literature Accuracy

**Hard limit:** I cannot run your pipeline, so there are **no accuracy numbers for your system in this document**. Anything labelled "published" comes from papers (listed in §7 with caveats). Your numbers come from running §2–§5.

---

## 1. What "accuracy" means per path

You have different paths with different success definitions. Do not average them into one number.

| Path | Question | Primary metric |
|---|---|---|
| T1 Recognition | did text → correct formula? | exact-match rate on a labelled text set |
| T2 Classification | doped vs undoped, host/dopant/site correct? | accuracy + confusion matrix; site-correct rate |
| T3 DB retrieval | did we return the right database structure? | `StructureMatcher` match vs ground-truth id; dedupe correctness |
| T4 Polymorph | did the picker list the right candidates? | recall@k of the known polymorphs |
| T5 Undoped generation | does the generated structure match the known one? | match rate (with *DB entry excluded*), RMSE, SG match, lattice error |
| T6 Doped generation | right site? right composition? physically valid? | site-correct rate, composition drift, charge balance, E above reference |
| T7 Validation gate | does it reject bad structures? | false-accept / false-reject on seeded defects |
| T8 End-to-end hand-off | does the CIF survive prediction? | % of outputs accepted by `predict-properties` |
| T9 Operational | speed, failures, determinism | latency p50/p95, failure by code, rerun variance |

---

## 2. The 100-compound structure set (10 families × 10)

Ground truth is **fetched automatically** from MP/COD (experimental entries, `theoretical=False`), not typed by hand, so I am not asserting space groups from memory. Compounds with several real polymorphs are marked ★ — score them with **recall@k over known experimental polymorphs**, not a single answer.

| # | Family | Compounds |
|---|---|---|
| 1 | Rock salt | NaCl, KCl, LiF, MgO, CaO, NiO, CoO, NaBr, KBr, LiCl |
| 2 | Fluorite / antifluorite | CaF2, SrF2, BaF2, CeO2, UO2, ThO2, Li2O, Na2O, Li2S, K2O |
| 3 | Zincblende / wurtzite | ZnS★, GaAs, InP, GaN★, ZnO★, AlN★, CdTe★, CuCl★, InAs, GaP |
| 4 | Perovskite | SrTiO3, BaTiO3★, CaTiO3, LaAlO3, PbTiO3★, SrZrO3, BaZrO3, KNbO3★, CsPbBr3★, BiFeO3★ |
| 5 | Spinel | MgAl2O4, Fe3O4, Co3O4, NiFe2O4, ZnFe2O4, MnFe2O4, CoFe2O4, LiMn2O4★, ZnAl2O4, MgFe2O4 |
| 6 | Garnet + NASICON | Y3Al5O12, Li7La3Zr2O12★, Gd3Ga5O12, Ca3Al2Si3O12, Mg3Al2Si3O12, NaZr2(PO4)3★, LiTi2(PO4)3, Na3V2(PO4)3★, LiZr2(PO4)3★, Li3Sc2(PO4)3★ |
| 7 | Li/Na-ion cathodes | LiFePO4, LiMnPO4, LiCoPO4, LiNiPO4, LiCoO2★, LiNiO2, LiCrO2, LiMnO2★, Li2MnO3, NaCoO2★ |
| 8 | Binary oxides | TiO2★, SnO2, MnO2★, Al2O3★, Fe2O3★, Cr2O3, V2O5, WO3★, MoO3, ZrO2★ |
| 9 | Intermetallics / Heusler | Cu3Au, NiAl, Ni3Al, Fe3Al, MgCu2, TiNi★, FeAl, Co2MnSi, Cu2MnAl, Fe2VAl |
| 10 | Chalcogenides / halides / sulfide electrolytes | MoS2★, WS2★, TiS2, Bi2Se3, Bi2Te3, SnS★, PbS, Li3PS4★, Li6PS5Cl, Li10GeP2S12 |

Rationale: families 1–4 are easy-to-moderate (small cells, high symmetry), 5–7 are mid, 6 and 10 contain large/complex cells (stress tests), 9 tests metals. Expect accuracy to *fall* from family 1 to 6/10.

### Test design rules (non-negotiable)

1. **Leave-out protocol.** For T5, *disable* DB retrieval for the target (exclude its MP/OQMD/JARVIS/COD ids). Otherwise you are testing the database, not the generator.
2. **Leakage check.** CrystaLLM was trained on a large CIF corpus drawn from public databases. Separate "likely seen" (old, famous) from "likely unseen" (recent/post-cutoff) compounds; report both.
3. **Seeds.** Fix seeds; run each compound ≥3 times; report variance.
4. **Report per family**, never only the global mean.
5. **Record the full trace** (`01_*` step tracker) for every run.

---

## 3. The 20-case doped set (literature-known sites)

Evaluate **site correctness, composition, charge, plausibility** — a ground-truth CIF may not exist for all.

| # | Input formula / request | Host | Known doping site | Compensation |
|---|---|---|---|---|
| 1 | Li6.25Al0.25La3Zr2O12 | LLZO garnet | Al³⁺ on Li sites | Li vacancies |
| 2 | Li6.5La3Zr1.5Ta0.5O12 | LLZO | Ta⁵⁺ on Zr (16a) | Li vacancies |
| 3 | Li6.4Ga0.2La3Zr2O12 | LLZO | Ga³⁺ on Li | Li vacancies |
| 4 | Ce0.8Sm0.2O1.9 | CeO2 | Sm³⁺ on Ce | O vacancies |
| 5 | Ce0.8Gd0.2O1.9 | CeO2 | Gd³⁺ on Ce | O vacancies |
| 6 | Zr0.92Y0.08O1.96 | ZrO2 | Y³⁺ on Zr | O vacancies |
| 7 | Zn0.97Al0.03O | ZnO | Al³⁺ on Zn | electron (n-type) |
| 8 | Sr0.9La0.1TiO3 | SrTiO3 | La³⁺ on Sr (A-site) | electron / Ti³⁺ |
| 9 | SrTi0.9Nb0.1O3 | SrTiO3 | Nb⁵⁺ on Ti | electron |
| 10 | LiNi0.8Mn0.1Co0.1O2 | LiNiO2/LiCoO2 layered | mixed TM layer | — |
| 11 | LiNi1/3Mn1/3Co1/3O2 | layered | mixed TM layer | — |
| 12 | LiNi0.5Mn1.5O4 | LiMn2O4 spinel | Ni²⁺ on octahedral | Mn⁴⁺ |
| 13 | Co0.5Zn0.5Fe2O4 | CoFe2O4 spinel | Zn²⁺ tetrahedral | cation redistribution |
| 14 | La0.7Sr0.3MnO3 | LaMnO3 | Sr²⁺ on La | Mn³⁺→Mn⁴⁺ |
| 15 | Ba0.5Sr0.5TiO3 | BaTiO3/SrTiO3 | A-site mix | none (isovalent) |
| 16 | Li1.3Al0.3Ti1.7(PO4)3 | LiTi2(PO4)3 (NASICON) | Al³⁺ on Ti | Li interstitial |
| 17 | Li3.4Si0.4P0.6S4 | Li3PS4 | Si⁴⁺ on P | Li interstitial |
| 18 | Mg0.1Zn0.9O | ZnO | Mg²⁺ on Zn | none (isovalent) |
| 19 | TiO2 doped with 5 % Nb (Ti0.95Nb0.05O2) | TiO2 | Nb⁵⁺ on Ti | electron |
| 20 | Fe-doped CoFe2O4 variant (Co0.9Fe2.1O4) | spinel | Fe on Co site | inversion shift |

Cases 15 and 18 (isovalent) test that the classifier does not invent compensation. Cases 10–11 test multi-cation handling. Cases 12–14 stress the spinel/JT/regime logic.

Per-case checks: (a) host recognised? (b) site correct (match the "known site" column)? (c) composition within tolerance of target? (d) charge balanced or compensation consistent? (e) structure ordered or flagged disordered? (f) relaxed and converged? (g) `x_real` vs `x_target`.

---

## 4. Seeded-defect tests for the validation gate (T7)

Take 20 good CIFs and corrupt each one automatically. The gate should reject every corrupted file and accept the originals.

| Defect | How to inject |
|---|---|
| overlapping atoms | move two atoms to < 0.5 Å |
| occupancy > 1 | set a site's occupancy to 1.3 |
| wrong composition | delete one atom / add one |
| wrong SG header | edit `_symmetry_space_group_name_H-M` |
| charge imbalance | swap one species for a different-valence one |
| NaN coordinates | write `nan` |
| tiny/huge cell | scale lattice ×0.3 or ×3 |

Metrics: false-accept rate, false-reject rate.

---

## 5. Harness skeleton (runnable starting point)

Put in `tests/benchmark_cif_pipeline.py`. It calls the **API** so it tests what users use. Fill the `# TODO` parts.

```python
"""benchmark_cif_pipeline.py — run the 100-compound set and write a validation report."""
import json, time, csv, sys, statistics as st
from pathlib import Path
import requests
from pymatgen.core import Structure
from pymatgen.analysis.structure_matcher import StructureMatcher
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
from mp_api.client import MPRester

API = "http://localhost:8000/cif/api/generate"
MATCH_STRICT = StructureMatcher(ltol=0.2, stol=0.3, angle_tol=5)
MATCH_LOOSE  = StructureMatcher(ltol=0.3, stol=0.5, angle_tol=10)   # benchmark-style

def ground_truth(formula, mpr):
    """Return list of experimental MP structures (polymorphs) for formula."""
    docs = mpr.materials.summary.search(formula=formula, theoretical=False,
                                        fields=["material_id","structure","symmetry","energy_above_hull"])
    return [(d.material_id, d.structure, d.symmetry.number) for d in docs]

def run_case(formula, exclude_db=True, seed=0):
    body = {"formula": formula, "seed": seed}          # TODO match your GenerationRequest schema
    if exclude_db:
        body["disable_db_search"] = True                # TODO add this flag to webapp/orchestrator
    t0 = time.perf_counter()
    r = requests.post(API, json=body, timeout=1800)
    dt = time.perf_counter() - t0
    return r.status_code, (r.json() if r.ok else {"error": r.text}), dt

def score(formula, family, result, truths):
    out = {"formula": formula, "family": family, "source": result.get("source"),
           "is_reliable": result.get("is_reliable"), "match_strict": False, "match_loose": False,
           "sg_match": False, "rmsd": None, "vol_err_pct": None}
    cif = result.get("cif_string")
    if not cif or not truths: return out
    try: gen = Structure.from_str(cif, fmt="cif")
    except Exception: out["source"] = "unparseable"; return out
    gen_sg = SpacegroupAnalyzer(gen, symprec=0.01).get_space_group_number()
    best = None
    for mid, ts, sg in truths:
        out["match_strict"] |= MATCH_STRICT.fit(gen, ts)
        out["match_loose"]  |= MATCH_LOOSE.fit(gen, ts)
        out["sg_match"]     |= (gen_sg == sg)
        rms = MATCH_LOOSE.get_rms_dist(gen, ts)
        if rms and (best is None or rms[0] < best[0]): best = (rms[0], mid, ts)
    if best:
        out["rmsd"] = best[0]
        out["vol_err_pct"] = 100*(gen.volume/len(gen) - best[2].volume/len(best[2]))/(best[2].volume/len(best[2]))
    return out

if __name__ == "__main__":
    cases = list(csv.DictReader(open("tests/cases_100.csv")))   # columns: formula,family
    rows = []
    with MPRester() as mpr:
        for c in cases:
            truths = ground_truth(c["formula"], mpr)
            for seed in (0, 1, 2):
                code, res, dt = run_case(c["formula"], seed=seed)
                row = score(c["formula"], c["family"], res, truths)
                row.update({"seed": seed, "http": code, "seconds": dt})
                rows.append(row)
    Path("reports").mkdir(exist_ok=True)
    json.dump(rows, open("reports/raw_results.json", "w"), indent=2)
    # TODO: aggregate by family -> reports/validation_report.md using §6 template
```

Latency test (for the DB vs local-mirror question):

```python
import time, statistics as st
def time_it(fn, formulas, n=3):
    t = []
    for f in formulas:
        for _ in range(n):
            t0 = time.perf_counter(); fn(f); t.append(time.perf_counter()-t0)
    return {"p50": st.median(t), "p95": sorted(t)[int(0.95*len(t))-1], "n": len(t)}
# run for: mp_query, oqmd_query, jarvis_query, cod_query, local_mirror_query, all_parallel
```

---

## 6. Validation report template (what every run must output)

```markdown
# CIF Pipeline Validation Report
Run id: <uuid>   Date: <iso>   Git SHA: <sha>
Pipeline version: <x>   CrystaLLM ckpt hash: <h>   MACE: <model/version>   ASE: <v>   pymatgen: <v>
Hardware: <GPU/CPU>   Seeds: [0,1,2]   DB search: disabled for T5

## 1. Summary
| Test | N | Pass | Fail | Rate |
| T1 recognition | | | | |
| T2 classification | | | | |
| T3 DB retrieval | | | | |
| T4 polymorph recall@k | | | | |
| T5 undoped generation (leave-out) | | | | |
| T6 doped generation | | | | |
| T7 gate false-accept / false-reject | | | | |
| T8 hand-off to predict-properties | | | | |

## 2. By family (T5)
| Family | N | match_strict | match_loose | SG match | median RMSD | median |ΔV/atom| % | reliable % |

## 3. Failure breakdown by error code
| Code | Count | Example formula | Step |

## 4. Latency
| Step | p50 | p95 |   (and total)

## 5. Determinism
| Compound | seeds | same SG? | energy spread (meV/atom) |

## 6. Per-compound table (appendix)
formula | family | source | tier | SG gen | SG truth | RMSD | ΔV % | E_rel (meV/atom) | converged | notes

## 7. Known limitations of this run
<what was excluded, leakage assessment, tolerance choices>
```

### What to put in each per-compound row (the "elements to check")

| Field | Why |
|---|---|
| `source`, `tier` | what the user actually got |
| `trace` (step list, status, ms, code) | where it failed |
| formula in vs formula out, composition drift % | integrity |
| `is_ordered` | usable by ML? |
| SG at `symprec` sweep | symmetry stability |
| lattice a,b,c,α,β,γ; volume/atom vs truth | accuracy |
| min interatomic distance | physical validity |
| charge balance (SMACT / BVS) | chemistry validity |
| relaxation: converged, steps, max force, ΔV % | numerical health |
| energy/atom (MACE), E vs best alternative polymorph | stability proxy |
| `StructureMatcher` strict & loose, RMSD | ground-truth agreement |
| simulated XRD vs truth XRD similarity | independent check |
| runtime, device | cost |

---

## 7. Literature numbers (published, not yours) and caveats

All numbers below were retrieved from papers/aggregators during this session; **check the original table before quoting**.

### 7.1 Crystal-structure *prediction* (given composition, reproduce the known structure): match rate

| Method | Perov-5 | Carbon-24 | MP-20 | MPTS-52 | Source note |
|---|---|---|---|---|---|
| CDVAE | 45.31 | 17.09 | 33.90 | 5.34 | FlowMM slides |
| DiffCSP | 52.02 | 17.54 | 51.49 | 12.19 | FlowMM slides |
| FlowMM | 53.15 | 23.47 | 61.39 | 17.54 | FlowMM slides |
| CrystaLLM | 47.95 | 21.13 | 58.7 | 19.21 | third-party aggregator listing; CrystaLLM paper uses 20 attempts, k=10, T=1.0 |
| MAPPS | — | — | 63.9 | 27.6 | alphaxiv summary |

Metric: pymatgen `StructureMatcher` (loose benchmark tolerances ltol 0.3, stol 0.5, angle 10°).

### 7.2 *De novo* generation (stable, unique, novel)

| Method | SUN % | Stable % | Notes |
|---|---|---|---|
| MatterGen (Alex-MP-20) | 38.57 | 74.41 | MatterGen release table |
| MatterGen-MP (MP-20 only) | 22.27 | 42.19 | |
| DiffCSP (Alex-MP-20) | 33.27 | 63.33 | |
| DiffCSP (MP-20) | 12.71 | 36.23 | |
| CDVAE | 13.99 | 19.31 | |

Another paper (CrystalDiT) reports much lower SUN for MatterGen (≈3.4–3.7 %) and FlowMM (≈4.2–4.4 %) under its own protocol — **the same model gets different numbers under different definitions/protocols**. Always compare under one protocol.

### 7.3 Structure from powder XRD

| Method | Result | Dataset |
|---|---|---|
| PXRDGen | 82 % match (1 sample), 96 % (20 samples) for valid compounds; 75 %/88 % over all compounds | MP-20 |
| XtalNet | 95.0 % top-10 match (hMOF-100); 90.2 % / 79 % cited elsewhere (hMOF-100 / hMOF-400, different versions) | MOF datasets |

### 7.4 Caveats you must carry into any claim you make

1. These measure **reproducing known structures**, not discovering new ones.
2. Match-rate tolerances are loose; a NeurIPS 2025 paper argues the metric can mislead.
3. MP-20-style datasets are drawn from the same databases the models train on → leakage risk.
4. Numbers for *your* pipeline need *your* run. Your stack adds DB retrieval (which makes in-DB compounds ~100 % by construction) and MACE relaxation (which changes results).
5. "Stable" in generation papers is defined by a DFT E_hull threshold that differs between papers.

---

## 8. Platforms that produce CIFs (where to get ground truth or alternatives)

| Kind | Examples | Note |
|---|---|---|
| Experimental DBs | ICSD (paid), COD (open), CSD (organic/MOF, paid) | ground truth for experiment |
| DFT DBs | Materials Project, OQMD, JARVIS-DFT, AFLOW, Alexandria, GNoME | ground truth for DFT-like structures; coverage differs |
| ML generators | CrystaLLM, MatterGen, DiffCSP/DiffCSP++, FlowMM, CDVAE | accuracy table above |
| Classical CSP | AIRSS, USPEX, CALYPSO, PyXtal (random symmetric structures) | accurate but compute-heavy; not benchmarked here |
| Experiment → structure | PXRDGen, XtalNet (ML); GSAS-II, FullProf, TOPAS, EXPO (classical) | see `05_*` |

---

## 9. Acceptance gates to adopt (starting points, calibrate with your first run)

These are proposals, not promises:

- DB-retrieval path: returned CIF must equal the DB structure (match strict = True) in 100 % of cases.
- Gate: false-accept on seeded defects = 0 % on the 20-CIF corruption test.
- Hand-off: 0 % of `tier B/A` outputs rejected by `predict-properties` for being disordered.
- Doped set: composition drift ≤ 3 % (or document why not), site-correct ≥ target you set after seeing run 1.
- Determinism: same seed ⇒ same SG and energy within a stated tolerance.

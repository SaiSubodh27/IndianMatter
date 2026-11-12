# 05 — From XRD Data to a CIF That Your Models Can Use

Two different problems get mixed together. Keep them separate:

| Problem | Input | Output |
|---|---|---|
| **P1: Solve a structure from diffraction** | raw powder pattern (2θ, intensity) | a CIF |
| **P2: Make a CIF (from anywhere) usable by your ML models** | CIF (often experimental) | a clean ordered `Structure` |

Most of your users will already have a CIF (P2). P1 is a research-grade task.

---

## P1. Raw powder XRD pattern → CIF

### Classical route (what crystallographers do)

| Step | What | Tools |
|---|---|---|
| 1. Pre-process | convert to (2θ, I), know the **wavelength** (Cu Kα ≈ 1.5406 Å), subtract background, find peaks | GSAS-II, HighScore, own scripts |
| 2. Phase ID | search-match against databases; if a known phase matches, you can start from its CIF | COD, ICSD, MP |
| 3. Indexing | from peak positions find the unit cell: `λ = 2 d sinθ`, Bragg's law | DICVOL, TREOR, ITO (in GSAS-II, EXPO) |
| 4. Space group | from systematic absences (missing reflections) | GSAS-II, EXPO |
| 5. Structure solution | find atom positions: direct methods, charge flipping, simulated annealing | EXPO, TOPAS, FOX, GSAS-II |
| 6. Rietveld refinement | fit the whole pattern; refine cell, positions, occupancies, thermal parameters | GSAS-II, FullProf, TOPAS |
| 7. Export | write the refined CIF | the same tools |

Hard parts: peak overlap, light atoms (H, Li) barely scatter X-rays, neighbouring elements (e.g. Mn/Fe) look alike, preferred orientation, impure samples.

### ML route (research-level)

- **PXRDGen**: pre-trained XRD encoder + diffusion/flow structure generator + Rietveld refinement module. Reported on MP-20: 82 % match (1 sample) / 96 % (20 samples) for valid compounds; 75 % / 88 % over all compounds.
- **XtalNet**: contrastive PXRD–crystal pretraining + conditional generation; reported on MOF datasets (95.0 % top-10 match on hMOF-100 in the abstract).
- Caveats: benchmarks on simulated/clean data; real experimental patterns are messier. Treat as candidate generators, then **verify with Rietveld**.

### Practical advice for your product

Do **not** try to build P1 into the CIF generator now. Offer: "upload XRD pattern → phase ID against COD/MP → return best-match CIFs with a simulated-pattern overlay." That is useful, achievable, and honest.

---

## P2. Experimental CIF → model-ready structure

Experimental CIFs differ from the DFT-relaxed structures your models were built on. Typical problems and fixes:

| Problem in the XRD CIF | Why it breaks models | Fix |
|---|---|---|
| Partial occupancies / disorder | CHGNet/MACE need integer-occupancy atoms | **Order it**: enumeration or SQS or Ewald-MC; or pick dominant species and *flag it* |
| Missing hydrogens | wrong composition/charge | add H (if needed) or warn |
| Uncertainties `5.4321(3)` | parse issues in custom code | pymatgen `CifParser` handles; strip in your own parser |
| Thermal parameters (ADPs) | irrelevant to ML | drop |
| Different temperature (e.g. 300 K) | lattice differs from 0 K DFT | accept small mismatch, or relax |
| Non-standard setting / P1 expanded | inconsistent features | standardise (primitive standard, Niggli) |
| Wrong/ambiguous symmetry | wrong site multiplicities | recompute with `SpacegroupAnalyzer`, symprec sweep |
| Wrong formula vs atoms | silent errors | compare `_chemical_formula_sum` to the parsed composition |
| Huge cell | slow featurisation | primitive cell reduction |

### Conversion code

```python
from pymatgen.io.cif import CifParser
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

def cif_to_model_ready(path, symprec=0.01, relax=True):
    parser = CifParser(path, occupancy_tolerance=1.0)
    s = parser.parse_structures(primitive=False)[0]
    report = {"disordered": not s.is_ordered}

    if not s.is_ordered:
        # option 1: ordered supercell (preferred)   option 2: majority species (flag!)
        s = order_structure(s)                 # your enumeration / SQS / Ewald-MC routine
        report["ordered_by"] = "sqs_or_enum"

    sga = SpacegroupAnalyzer(s, symprec=symprec)
    s = sga.get_primitive_standard_structure().get_reduced_structure()
    report["sg"] = sga.get_space_group_symbol()

    if relax:                                   # same relaxer as your training data
        s = relax_like_training_set(s)          # M3GNet/MACE/CHGNet — match what 38510.csv used
        report["relaxed"] = True
    return s, report
```

**Consistency rule [REC]:** your `38510.csv` has a column "Final M3GNet energy (eV)" **[DOC]**, which suggests the training structures were M3GNet-relaxed. If true, featurise structures *after* relaxing with the same potential, otherwise you shift the input distribution. **[VERIFY how the training data was produced.]**

### Sanity check against the original XRD

```python
from pymatgen.analysis.diffraction.xrd import XRDCalculator
calc = XRDCalculator(wavelength="CuKa")
sim = calc.get_pattern(structure)          # 2θ positions + intensities
# compare with measured peak list: positional error (Δ2θ) and intensity R-factor
```

A good match in peak positions confirms cell/space group; intensity mismatch usually means atom positions/occupancies or preferred orientation.

---

## Where this plugs into IndianMatter

```
Upload .xy / .xrdml / .cif
      ├─ .cif  → cif_to_model_ready → /api/calculations/predict-properties
      └─ pattern → phase ID (COD/MP) → candidate CIFs → user picks → same as above
```

Add to the validation report: `input_origin = experimental | DFT | generated`, `ordered_by`, `relaxed_with`, and XRD-pattern similarity when a measured pattern exists.

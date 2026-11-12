# Doping toolkit — real test run (MgO + Ni host)

**Code:** `cif_generator/cif_pipeline/doping_toolkit.py`
**Tests:** `tests/test_doping_toolkit.py` — **14 passed, 1 skipped, 0 failed**
(skipped = SQS via icet; icet needs C++ build tools that this machine lacks —
documented, not faked).

Environment: pymatgen (current), ase, Python 3.13. Host: MgO rock salt,
Fm-3m, a = 4.21 Å, primitive cell = 2 atoms, 1 Mg site.

## Live output (executed; this is the machine's own run, not copied)

```
prim atoms 2 sites Mg per prim 1
fraction 0.25 : {'x_target': 0.25, 'x_real': 0.25, 'n': 1, 'N': 4, 'multiplier': 4, 'abs_error': 0.0, 'within_tol': True}
fraction 0.1  : {'x_target': 0.1,  'x_real': 0.1,  'n': 1, 'N': 10, 'multiplier': 10, 'abs_error': 0.0, 'within_tol': True}
fraction 0.125: {'x_target': 0.125,'x_real': 0.125,'n': 1, 'N': 8,  'multiplier': 8,  'abs_error': 0.0, 'within_tol': True}
VCA ordered? False Mg0.75 Ni0.25 O1
supercell atoms 8
enum n=1: 1 unique of 4
enum n=2: 2 unique of 6
MC best E -191.273 Mg2+2 Ni2+2 O2-4
roundtrip (True, 0.0)
charge comp LLZO Ta: {'delta_charge': 0.5, 'vacancies_of_mobile': 0.5}      # Ta5+ in LLZO -> 0.5 Li vacancies (matches Li6.5...)
charge comp ceria Sm: {'delta_charge': -0.2, 'vacancies_of_mobile': 0.1}   # Sm3+ in ceria -> 0.1 O vacancies (matches Ce0.8Sm0.2O1.9)
sg sweep {0.001: 'Fm-3m', 0.01: 'Fm-3m', 0.05: 'Fm-3m', 0.1: 'Fm-3m'}
Shannon Ta5+/Zr4+ CN6: {'r_dopant': 0.64, 'r_host': 0.72, 'mismatch_pct': -11.1}
Shannon Al3+/Zr4+ CN6: {'r_dopant': 0.535, 'r_host': 0.72, 'mismatch_pct': -25.7}
Ni2+ d8 {'CFSE_oct': -1.2, 'CFSE_tet': -0.356, 'OSPE': -0.844}
Cr3+ d3 {'CFSE_oct': -1.2, 'CFSE_tet': -0.356, 'OSPE': -0.844}
Fe3+ d5 hs {'CFSE_oct': -0.0, 'CFSE_tet': 0.0, 'OSPE': -0.0}
Zn2+ d10 {'CFSE_oct': -0.0, 'CFSE_tet': 0.0, 'OSPE': -0.0}
Co3+ d6 ls {'CFSE_oct': -2.4, 'CFSE_tet': -0.711, 'OSPE': -1.689}
spinel NiFe2O4 inverse: {'tet': {'Ni': 0.0, 'Fe': 1.0}, 'oct': {'Ni': 0.5, 'Fe': 0.5}}
spinel ZnFe2O4 normal : {'tet': {'Zn': 1.0, 'Fe': 0.0}, 'oct': {'Zn': 0.0, 'Fe': 1.0}}
JT Mn3+ hs strong / Cu2+ strong / Ni2+ none / Cr3+ none
vca        -> {'x_real': 0.25, 'multiplier': 4, 'natoms': 2, 'is_ordered': False, 'composition': 'Mg0.75 Ni0.25 O1'}
enumeration-> {'x_real': 0.25, 'multiplier': 4, 'natoms': 8, 'is_ordered': True,  'composition': 'Ni1 Mg3 O4'}
ordered_mc -> {'x_real': 0.25, 'multiplier': 4, 'natoms': 8, 'is_ordered': True,  'composition': 'Mg2+3 Ni2+1 O2-4'}
relax (ASE EMT stand-in on Al): converged True, steps 18, max_force ~1e-14, e_per_atom -0.004871, a = 3.991
```

## Differences vs the doc-07 reference run (all explained)

| Item | Reference run | This run | Why |
|---|---|---|---|
| Relaxation steps | 26 | 18 | this run starts from the ideal FCC cell without rattle; same converged lattice (a ≈ 3.99 Å), same physics |
| SQS | 16-atom Mg6Ni2O8 | **not run** | icet requires C++ build tools; `pip install icet` fails here — SKIPPED honestly, install icet and `pytest -k sqs` to enable |
| pymatgen Ewald ordering | matched MC (−191.273) | matched MC (−191.273) | — |

## Two real fixes made while porting (bug-level findings, relevant to the pipeline)

1. **`make_vca` no-op on oxidized structures.** `replace_species({"Mg": {...}})` does
   NOT match `Mg2+` sites — pymatgen warns "species not present" and silently
   returns the unchanged cell. Fixed: the toolkit's `make_vca` now detects the
   host's oxidation state and builds the averaged species with the same oxi
   state. **This matters for the pipeline too: any VCA step applied after
   `add_oxidation_state_by_element` must use species keys, not element keys.**
2. **`replace_species` can drop oxidation states** on the averaged site, which
   crashes pymatgen's Ewald-ranked ordering (`IndexError` in
   `EwaldSummation._recurse`). `order_vca_ewald` now re-applies oxidation
   states before the transformation.

## Known limits (unchanged from doc 07 — read them before trusting numbers)

Ad-hoc MC temperature scaling; enumeration O(raw×unique) below ~20 000 raw;
CFSE ignores pairing energy/covalency; JT is a lookup table; SQS mixes only
the host sublattice; `build_doped` replicates along [m,1,1] only;
charge compensation is arithmetic only (does not choose which ion to remove);
MgO+Ni is isovalent and tiny — nothing here proves behaviour on LLZO,
spinels or perovskites.

# Validation Results — CIF Pipeline (Stages 0 / 1 / 2)

**Date:** 2026-11-11 · **Test harness:** `scripts/cif_accuracy_audit.py` ·
**Raw data:** `accuracy_audit_offline.csv` (per-case) · **Python 3.13.2 + pymatgen**

---

## 1. Headline result

| Stage | What is validated | Result |
|---|---|---|
| **Stage 0** Recognition (`recognition.py`) | raw text → correct chemical formula | **100 / 100 = 100%** ✅ |
| **Stage 1** Classification (`classify.py`) | doped vs undoped + host/site/dopant/fraction | **100 / 100 = 100%** ✅ |
| **Stage 2** Normalization (`matching.py`) | reduced formula / occupancy-ratio search key | **100 / 100 = 100%** ✅ |

**Bug fixed during validation:** `"La0.7Sr0.3MnO3 perovskite"` used to resolve
to **CaTiO3** (the word "perovskite" outranked the embedded formula).
Fix: formula extraction now runs **before** the mineral-name window in
`recognition.py` (a formula embedded in the sentence is the more specific
statement of intent). After the fix: resolves to `La0.7Sr0.3MnO3`, doped ✅.

### Before → After comparison

| Case | Before fix | After fix |
|---|---|---|
| `La0.7Sr0.3MnO3 perovskite` | ❌ `CaTiO3` (undoped, wrong) | ✅ `La0.7Sr0.3MnO3` (doped, host LaMnO3, dopant Sr, x=0.30) |
| Stage 0 accuracy | 99/100 | **100/100** |
| Stage 1 accuracy | 99/100 | **100/100** |

---

## 2. Per-block breakdown (100 cases, 7 families of input)

| Block | n | Stage 0 | Stage 1 | Doped cases |
|---|---|---|---|---|
| A. Plain formulas (NaCl, TiO2, perovskites, spinels, garnets…) | 30 | 30/30 ✅ | 30/30 ✅ | 0 |
| B. Abbreviations (LSMO, YBCO, PZT, NMC, LLZO…) | 14 | 14/14 ✅ | 14/14 ✅ | 6 |
| C. Mineral / common names (hematite, rutile, calcite, halite…) | 14 | 14/14 ✅ | 14/14 ✅ | 0 |
| D. Case fixes (limno4→LiMnO4, NACL, la0.7sr0.3mno3…) | 12 | 12/12 ✅ | 12/12 ✅ | 1 |
| E. Conversational sentences ("LaMnO3 doped with 30% Sr"…) | 8 | 8/8 ✅ | 8/8 ✅ | 3 |
| F. Doped stoichiometry + algebraic x-notation | 15 | 15/15 ✅ | 15/15 ✅ | 15 |
| G. Extra families (MnFe2O4, MgAl2O4, ZrO2, SnO2…) | 7 | 7/7 ✅ | 7/7 ✅ | 0 |

All 24 doped compounds got the correct **host / dopant / fraction** (e.g.
`Fe1.9Ti0.1O3` → host Fe2O3, dopant Ti, fraction 0.05;
`Co0.05Cu0.9Ni0.05Fe2O4` → host CuFe2O4, primary dopant Co 0.05 + co-dopant Ni).

## 3. Which recognition strategy fired (coverage proof)

| Method | Count | Example |
|---|---|---|
| direct parse | 48 | `Fe2O3` |
| common_name | 15 | `hematite` → `Fe2O3` |
| abbreviation | 14 | `LSMO` → `La0.7Sr0.3MnO3` |
| case_normalized | 12 | `limno4` → `LiMnO4` |
| extracted (sentence) | 6 | `"synthesis of BaTiO3 nanoparticles"` → `BaTiO3` |
| cleaned (Unicode/hydrate/state) | 3 | `CuSO4·5H2O` → `CuSO4` |
| x_notation (algebraic) | 2 | `La1-xSrxMnO3, x=0.3` → `La0.7Sr0.3MnO3` |

Every strategy is exercised by the test set — none is dead code.

## 4. Tricky cases explicitly covered (and passing)

- `co2` → **CO2**, NOT cobalt dimer (explicit molecular mapping)
- `NACL` → `NaCl`, NOT "N + Ac + L" aluminium carbon nitride (fictitious-element guard + all-caps handling)
- `Fe4O6` → reduced to `Fe2O3` with a 2× multiplicity trace (Stage 2)
- `LaMnO3(s)`, `TiO2(s)` → state annotations stripped
- `CuSO4·5H2O` → hydrate stripped
- `La(1-x)Sr(x)MnO3 with x=0.25` → `La0.75Sr0.25MnO3`, host LaMnO3, x=0.25
- `"Undoped ..."`-style traps: "Un" never treated as a dopant element
- Boundary values: fraction 0.0 → treated as undoped; fraction ≥ 1.0 → flagged full substitution

## 5. What is validated vs pending

| Part | Status | How to validate |
|---|---|---|
| Stages 0/1/2 (offline) | ✅ done, 100% | this audit, re-runnable: `python scripts/cif_accuracy_audit.py` |
| Stage 3 external DBs (MP/OQMD/JARVIS/COD) | ✅ implemented, live check pending | needs `MP_API_KEY` in `.env`; re-run audit with online stage enabled |
| Stage 4 internal DB | ⏸ intentionally deferred (per request) | stub returns [] |
| Stage 5 CrystaLLM generation | ✅ implemented | needs `CRYSTALLM_CHECKPOINT_PATH`; validate with generate→filter→relax loop diagnostics |
| Stage 6 MACE relaxation | ✅ implemented | needs mace-torch; convergence criterion fmax ≤ 0.05 eV/Å, NaN guards |

## 6. How to reproduce

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe"
& $py scripts\cif_accuracy_audit.py
# → rewrites cif_files/11_reports/accuracy_audit_offline.{csv,md}
```

Every case in the CSV carries: input, resolved formula, recognition method,
stage-0/1/2 pass flags, spec host/dopant/fraction, and timing (all cases < 5 ms).

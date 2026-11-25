"""00_build_case_tables.py — write the three case CSVs from PART D of the brief.

Usage:
    python scripts/validation/00_build_case_tables.py [--out cif_validation/config]

Writes:
    cases_undoped_40.csv     PART D.1  (U01-U40)
    cases_doped_12.csv       PART D.2  (D01-D12)
    cases_recognition_12.csv PART D.3  (R01-R12)

The tables are transcribed verbatim from CIF_Pipeline_Validation_Agent_Brief.md
PART D. target_sg is a sanity HINT, not ground truth (brief D.1).
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ------------------------------------------------------------------ PART D.1
# case_id, family, family_name, formula, target_sg, polymorph_star, why
UNDOPED = [
    ("U01", "F1", "Rock-salt simple cubic", "NaCl", "225", "", "smallest realistic case"),
    ("U02", "F1", "Rock-salt simple cubic", "MgO", "225", "", "oxide, charge +/-2"),
    ("U03", "F1", "Rock-salt simple cubic", "LiF", "225", "", "light atoms"),
    ("U04", "F1", "Rock-salt simple cubic", "KBr", "225", "", "heavy halide"),
    ("U05", "F1", "Rock-salt simple cubic", "PbS", "225", "", "chalcogenide in rock-salt"),
    ("U06", "F2", "Fluorite / antifluorite", "CaF2", "225", "", "classic fluorite"),
    ("U07", "F2", "Fluorite / antifluorite", "CeO2", "225", "", "host for D03"),
    ("U08", "F2", "Fluorite / antifluorite", "Li2O", "225", "", "antifluorite, Li-ion relevant"),
    ("U09", "F2", "Fluorite / antifluorite", "Li2S", "225", "", "antifluorite"),
    ("U10", "F2", "Fluorite / antifluorite", "BaF2", "225", "", "larger cation"),
    ("U11", "F3", "Tetrahedral semiconductors", "ZnS", "216", "*", "both phases real; CN identical, only SG/stacking differs"),
    ("U12", "F3", "Tetrahedral semiconductors", "ZnO", "186", "*", "wurtzite stable, ZB metastable"),
    ("U13", "F3", "Tetrahedral semiconductors", "GaN", "186", "*", "wurtzite vs ZB"),
    ("U14", "F3", "Tetrahedral semiconductors", "GaAs", "216", "", "zincblende"),
    ("U15", "F3", "Tetrahedral semiconductors", "AlN", "186", "*", "wurtzite"),
    ("U16", "F4", "Perovskites", "SrTiO3", "221", "", "ideal cubic"),
    ("U17", "F4", "Perovskites", "BaTiO3", "", "*", "cubic / tetragonal / orthorhombic / rhombohedral phases"),
    ("U18", "F4", "Perovskites", "CaTiO3", "62", "", "Pnma tilts; symprec sensitivity"),
    ("U19", "F4", "Perovskites", "CsPbBr3", "", "*", "halide perovskite, phase-dependent"),
    ("U20", "F4", "Perovskites", "BiFeO3", "161", "", "R3c polar"),
    ("U21", "F5", "Spinels", "MgAl2O4", "227", "", "mostly normal"),
    ("U22", "F5", "Spinels", "Fe3O4", "227", "", "inverse"),
    ("U23", "F5", "Spinels", "NiFe2O4", "227", "", "inverse (strong OSPE of Ni2+)"),
    ("U24", "F5", "Spinels", "ZnFe2O4", "227", "", "normal"),
    ("U25", "F5", "Spinels", "LiMn2O4", "227", "*", "Mn3+ Jahn-Teller, low-T distortion"),
    ("U26", "F6", "Large-cell frameworks", "Y3Al5O12", "230", "", "garnet, 160 atoms conventional"),
    ("U27", "F6", "Large-cell frameworks", "Li7La3Zr2O12", "", "*", "cubic (230) vs tetragonal (142)"),
    ("U28", "F6", "Large-cell frameworks", "NaZr2(PO4)3", "", "*", "NASICON, rhombohedral/monoclinic"),
    ("U29", "F6", "Large-cell frameworks", "LiTi2(PO4)3", "167", "", "NASICON host for D10"),
    ("U30", "F6", "Large-cell frameworks", "Li6PS5Cl", "216", "", "argyrodite electrolyte"),
    ("U31", "F7", "Polymorph-rich oxides/cathodes", "TiO2", "136", "*", "rutile target; anatase 141, brookite 61"),
    ("U32", "F7", "Polymorph-rich oxides/cathodes", "ZrO2", "14", "*", "monoclinic target; tetragonal, cubic"),
    ("U33", "F7", "Polymorph-rich oxides/cathodes", "Al2O3", "167", "", "corundum"),
    ("U34", "F7", "Polymorph-rich oxides/cathodes", "LiCoO2", "166", "*", "layered; other polytypes/spinel-like"),
    ("U35", "F7", "Polymorph-rich oxides/cathodes", "LiFePO4", "62", "", "olivine"),
    ("U36", "F8", "Intermetallics, element, layered", "Cu3Au", "221", "", "ordered alloy"),
    ("U37", "F8", "Intermetallics, element, layered", "NiAl", "221", "", "B2"),
    ("U38", "F8", "Intermetallics, element, layered", "MgCu2", "227", "", "Laves"),
    ("U39", "F8", "Intermetallics, element, layered", "Si", "227", "", "elemental, covalent"),
    ("U40", "F8", "Intermetallics, element, layered", "MoS2", "194", "*", "2H vs 1T vs 3R, van der Waals"),
]

# ------------------------------------------------------------------ PART D.2
# case_id, request_formula, parent, dopant_replaced_expected, cn_expected,
# compensation, special_test, star (all-four-representations cases marked)
DOPED = [
    ("D01", "Li6.5La3Zr1.5Ta0.5O12", "LLZO garnet", "Ta5+ -> Zr4+", "6",
     "Li vacancies (0.5 per f.u.)", "large cell, parent polymorph (cubic)", ""),
    ("D02", "Li6.25Al0.25La3Zr2O12", "LLZO", "Al3+ -> Li+", "4",
     "3 Li lost per Al", "tiny x => supercell cap / x_real", ""),
    ("D03", "Ce0.8Sm0.2O1.9", "CeO2 fluorite", "Sm3+ -> Ce4+", "8",
     "O vacancies (0.1 per f.u.)", "all four representations", "C2"),
    ("D04", "Zr0.92Y0.08O1.96", "ZrO2", "Y3+ -> Zr4+", "8 in cubic",
     "O vacancies", "parent polymorph choice (monoclinic default vs cubic needed)", ""),
    ("D05", "Zn0.97Al0.03O", "ZnO wurtzite", "Al3+ -> Zn2+", "4",
     "electronic (no vacancy)", "3% => x_real rounding / E914", ""),
    ("D06", "Ba0.5Sr0.5TiO3", "BaTiO3 / SrTiO3", "Sr/Ba mixed A-site", "12",
     "none (isovalent)", "no spurious vacancies; all four representations", "C2"),
    ("D07", "La0.7Sr0.3MnO3", "LaMnO3", "Sr2+ -> La3+ (A-site)", "A-site",
     "Mn3+/Mn4+ electronic", "Jahn-Teller regime", ""),
    ("D08", "LiNi0.5Mn1.5O4", "LiMn2O4 spinel", "Ni2+ -> Mn", "6",
     "Mn4+", "ordered P4332 vs disordered Fd-3m polymorph", ""),
    ("D09", "Co0.5Zn0.5Fe2O4", "CoFe2O4 spinel", "Zn2+ -> tetrahedral A", "4",
     "cation redistribution", "inversion lambda", ""),
    ("D10", "Li1.3Al0.3Ti1.7(PO4)3", "LiTi2(PO4)3 NASICON", "Al3+ -> Ti4+", "6",
     "Li interstitial", "NASICON family", ""),
    ("D11", "LiNi1/3Mn1/3Co1/3O2", "layered LiCoO2", "Ni, Mn -> Co", "6",
     "none", "multi-cation TM layer", ""),
    ("D12", "Ti0.95Nb0.05O2", "TiO2", "Nb5+ -> Ti4+", "6",
     "electronic or Ti vacancy", "rutile vs anatase parent; all four representations", "C2"),
]

# ------------------------------------------------------------------ PART D.3
# case_id, input_text, expected_behaviour
RECOGNITION = [
    ("R01", "LLZO", "Li7La3Zr2O12 (acronym)"),
    ("R02", "lifepo4 cathode material 99%", "LiFePO4 (noise + case)"),
    ("R03", "NMC811", "LiNi0.8Mn0.1Co0.1O2 (acronym encodes ratio)"),
    ("R04", "Li1+xAlxTi2-x(PO4)3, x = 0.3", "Li1.3Al0.3Ti1.7P3O12, classified doped"),
    ("R05", "perovskite", "needs input / structure-type hint; must not silently guess a formula"),
    ("R06", "X2O3", "E201 pseudo-element"),
    ("R07", "C60@Li", "E102 unsupported syntax"),
    ("R08", "5 wt% Al in ZnO", "E102 / out of scope"),
    ("R09", "co", "E204 or needs-input (Co vs CO)"),
    ("R10", "Li0.5CoO2", "not doped (delithiated)"),
    ("R11", "Fe0.95O", "not doped (non-stoichiometric)"),
    ("R12", "", "E101"),
]


def write_csv(path: Path, header, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(ROOT / "cif_validation" / "config"))
    args = ap.parse_args()
    out = Path(args.out)

    write_csv(
        out / "cases_undoped_40.csv",
        ["case_id", "family", "family_name", "formula", "target_sg_hint",
         "polymorph_star", "why_in_set"],
        UNDOPED,
    )
    write_csv(
        out / "cases_doped_12.csv",
        ["case_id", "request_formula", "parent", "dopant_replaced_expected",
         "cn_expected", "compensation", "special_test", "c2_sweep"],
        DOPED,
    )
    write_csv(
        out / "cases_recognition_12.csv",
        ["case_id", "input_text", "expected_behaviour"],
        RECOGNITION,
    )

    assert len(UNDOPED) == 40, len(UNDOPED)
    assert len(DOPED) == 12, len(DOPED)
    assert len(RECOGNITION) == 12, len(RECOGNITION)
    print("counts OK: 40 undoped + 12 doped + 12 recognition = 52 CIF cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
